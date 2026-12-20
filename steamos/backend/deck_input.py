"""Controller buttons, read straight from the pads (standard library only).

The Deck's built-in pad is a USB HID device (Valve 28de:1205, interface 2).
Reading its raw reports works whatever the game's Steam Input layout is, and
never takes the pad from Steam. Button positions follow the Linux kernel's
hid-steam driver; the approach is the one Decktation (MIT, silverfoxy) proved
in Game Mode.

Every other pad (Xbox, PlayStation, Switch Pro... by cable, dongle or
Bluetooth) is read from its /dev/input/eventN, with the Deck's names for the
same buttons (LB = L1, View = View...), so one talk button works on both.

(3.12.3, ultanor) On a ROG Ally, Legion Go... SteamOS's InputPlumber takes the real pad for itself
and makes a pretend Deck pad (28de:12f0 - 12ff) with the Deck's own reports. Steam Controllers
(2015 and 2026) are raw HID too.
"""
import fcntl
import glob
import os
import select
import struct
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


OLD_BUTTONS = {  # Steam Controller 2015 (report type 1, kernel's hid-steam); its two grips = L4 / R4
    "A": (8, 7), "B": (8, 5), "X": (8, 6), "Y": (8, 4), "R1": (8, 2), "L1": (8, 3), "R2": (8, 0), "L2": (8, 1),
    "Up": (9, 0), "Right": (9, 1), "Left": (9, 2), "Down": (9, 3), "View": (9, 4), "Menu": (9, 6),
    "L4": (9, 7), "R4": (10, 0), "L3": (10, 6), "R3": (10, 2),
}
NEW_BUTTONS = {  # Steam Controller 2026 (reports 0x42 / 0x45 / 0x47, SDL's steam_triton driver)
    "A": 0, "B": 1, "X": 2, "Y": 3, "R3": 5, "View": 6, "R4": 7, "R5": 8, "R1": 9, "Down": 10, "Right": 11,
    "Left": 12, "Up": 13, "Menu": 14, "L3": 15, "L4": 17, "L5": 18, "L1": 19,
}


def parse_old(report):
    """(pure) The same for a 2015 Steam Controller."""
    r = bytes(report)
    if len(r) < 48 or r[0] != 1 or r[1] != 0 or r[2] != 1:
        return None
    held = {name for name, (byte, bit) in OLD_BUTTONS.items() if r[byte] & (1 << bit)}
    return held | ({"L2"} if r[11] >= 128 else set()) | ({"R2"} if r[12] >= 128 else set())


def parse_new(report):
    """(pure) The same for a 2026 Steam Controller."""
    r = bytes(report)
    if len(r) < 18 or r[0] not in (0x42, 0x45, 0x47):
        return None
    down, left, right = struct.unpack_from("<Ihh", r, 2)
    held = {name for name, bit in NEW_BUTTONS.items() if down >> bit & 1}
    return held | ({"L2"} if left >= TRIGGER_HELD else set()) | ({"R2"} if right >= TRIGGER_HELD else set())


def hid_kind(vendor, product, phys):
    """(pure) What a hidraw device is to us: "deck", "handheld" (InputPlumber's pretend Deck pad),
    "old" / "new" Steam Controller, or None."""
    if vendor != VALVE:
        return None
    if product == DECK:
        return "deck" if phys.endswith("/input2") else None  # (its other interfaces: mouse, keyboard)
    if 0x12F0 <= product <= 0x12FF:
        return "handheld"
    return {0x1102: "old", 0x1142: "old", 0x1302: "new", 0x1303: "new", 0x1304: "new", 0x1305: "new"}.get(product)


PARSE = {"deck": parse, "handheld": parse, "old": parse_old, "new": parse_new}


def find_hid(root="/sys/class/hidraw"):
    """Valve-style pads read raw: [(hidraw node, kind, name)]."""
    out = []
    for path in sorted(glob.glob(os.path.join(root, "hidraw*"))):
        try:
            with open(os.path.join(path, "device", "uevent")) as f:
                info = dict(line.strip().split("=", 1) for line in f if "=" in line)
            _bus, vendor, product = (int(x, 16) for x in info.get("HID_ID", "").split(":"))
        except (OSError, ValueError):
            continue
        kind = hid_kind(vendor, product, info.get("HID_PHYS", ""))
        if kind:
            name = {"deck": "Steam Deck", "handheld": info.get("HID_NAME") or "Handheld"}.get(kind, "Steam Controller")
            out.append((os.path.basename(path), kind, name))
    return out


class HidPad:
    """An open /dev/hidrawN."""

    def __init__(self, node, kind, name, folder="/dev"):
        self.node, self.kind, self.name = node, kind, name
        self.heard = False
        self.held, self.time = set(), 0
        # (hid-steam may need read-write even to deliver input)
        self.fd = os.open(os.path.join(folder, node), os.O_RDWR | os.O_NONBLOCK)

    def take(self, data):
        if len(data) >= 5 and data[0] == 1 and data[2] == 3 and data[4] == 1:
            held = set()  # (wireless receiver: pad gone)
        elif len(data) >= 2 and data[0] in (0x46, 0x79) and data[1] == 1:
            held = set()  # (the same, 2026)
        else:
            held = PARSE[self.kind](data)
        if held is None:
            return
        self.heard = True
        if held or self.held:
            self.time = time.monotonic()
        self.held = held

    def read(self):
        data = os.read(self.fd, 64)
        if not data:
            raise OSError("closed")
        self.take(data)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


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


# ---- every other pad (Linux evdev)
EV_SYN, EV_KEY, EV_ABS, SYN_DROPPED = 0, 1, 3, 3
EVENT = struct.Struct("llHHi")  # struct input_event
STEAM_PAD = 0x11FF  # Steam Input's own virtual Xbox pad (28de:11ff)
BTN_SOUTH = 0x130
PAD_KEYS = {
    0x130: "A", 0x131: "B", 0x133: "X", 0x134: "Y", 0x136: "L1", 0x137: "R1", 0x138: "L2", 0x139: "R2",
    0x13A: "View", 0x13B: "Menu", 0x13D: "L3", 0x13E: "R3",
    0x220: "Up", 0x221: "Down", 0x222: "Left", 0x223: "Right",
    0x2C4: "P1", 0x2C5: "P2", 0x2C6: "P3", 0x2C7: "P4",  # Elite paddles (xpad)
    0x224: "P1", 0x225: "P2", 0x226: "P3", 0x227: "P4",  # (newer kernels)
    0xA7: "Share",
}
# PlayStation and Switch pads report 0x133 as the top button; the Xbox driver reports it as X (left)
TOP_IS_133 = (0x054C, 0x057E)
ABS_X, ABS_Z, ABS_RX, ABS_RZ, ABS_GAS, ABS_BRAKE, HAT_X, HAT_Y = 0, 2, 3, 5, 9, 10, 16, 17


def bits(text):
    """(pure) A sysfs capability bitmap ("7cdb000000000000 0 0 0 0") -> the set of codes in it."""
    out = set()
    for word, value in enumerate(reversed(text.split())):
        value = int(value, 16)
        out.update(word * 64 + b for b in range(64) if value >> b & 1)
    return out


def trigger_axes(axes):
    """(pure) {axis: "L2" / "R2"}. Xbox over Bluetooth has brake / gas (its Z / RZ are the
    right stick); the others have Z / RZ, and the right stick on RX / RY."""
    if ABS_GAS in axes and ABS_BRAKE in axes:
        return {ABS_BRAKE: "L2", ABS_GAS: "R2"}
    if ABS_RX in axes and ABS_Z in axes and ABS_RZ in axes:
        return {ABS_Z: "L2", ABS_RZ: "R2"}
    return {}


class PadState:
    """(pure) One pad's evdev events -> the set of buttons held."""

    def __init__(self, vendor, axes, ranges=None):
        self.keys = dict(PAD_KEYS)
        if vendor in TOP_IS_133:
            self.keys[0x133], self.keys[0x134] = "Y", "X"
        self.triggers = trigger_axes(axes)
        self.ranges = ranges or {}
        self.held = set()

    def put(self, name, on):
        (self.held.add if on else self.held.discard)(name)

    def event(self, kind, code, value):
        if kind == EV_KEY and code in self.keys:
            self.put(self.keys[code], value)
        elif kind == EV_ABS and code == HAT_X:
            self.put("Left", value < 0)
            self.put("Right", value > 0)
        elif kind == EV_ABS and code == HAT_Y:
            self.put("Up", value < 0)
            self.put("Down", value > 0)
        elif kind == EV_ABS and code in self.triggers:
            low, high = self.ranges.get(code, (0, 255))
            self.put(self.triggers[code], value >= (low + high) / 2)


def find_pads(root="/sys/class/input"):
    """Every gamepad but the Deck's own: [(event node, vendor, product, name, axes)]."""
    out = []
    for path in sorted(glob.glob(os.path.join(root, "event*"))):
        def read(*part):
            with open(os.path.join(path, "device", *part)) as f:
                return f.read().strip()
        try:
            keys = bits(read("capabilities", "key"))
            axes = bits(read("capabilities", "abs"))
            vendor, product = int(read("id", "vendor"), 16), int(read("id", "product"), 16)
            name = read("name")
        except (OSError, ValueError):
            continue
        if BTN_SOUTH not in keys or ABS_X not in axes:
            continue
        if vendor == VALVE and product != STEAM_PAD:
            continue  # (the Deck's own pad or a Steam Controller again: hidraw above reads it)
        out.append((os.path.basename(path), vendor, product, name, axes))
    return out


def _ior(number, size):
    return 2 << 30 | size << 16 | ord("E") << 8 | number


class Pad:
    """An open /dev/input/eventN."""

    def __init__(self, node, vendor, product, name, axes, folder="/dev/input"):
        self.node, self.name = node, name
        self.steam = vendor == VALVE and product == STEAM_PAD
        # (a handheld's built-in pad, when InputPlumber has it: it never says anything itself)
        self.built_in = (vendor, product) == (0x045E, 0x028E) or vendor in (0x0B05, 0x17EF)
        self.heard = False  # (it has sent something since it was opened)
        self.fd = os.open(os.path.join(folder, node), os.O_RDONLY | os.O_NONBLOCK)
        self.state = PadState(vendor, axes)
        self.axes = [a for a in list(self.state.triggers) + [HAT_X, HAT_Y] if a in axes]
        self.sync()

    def sync(self):
        """What is held right now (after opening, or when the kernel dropped events)."""
        self.state.held = set()
        try:
            for axis in self.axes:
                info = struct.unpack("6i", fcntl.ioctl(self.fd, _ior(0x40 + axis, 24), bytes(24)))
                self.state.ranges[axis] = (info[1], info[2])
                self.state.event(EV_ABS, axis, info[0])
            down = fcntl.ioctl(self.fd, _ior(0x18, 96), bytes(96))
            for code in self.state.keys:
                if down[code // 8] >> (code % 8) & 1:
                    self.state.event(EV_KEY, code, 1)
        except OSError:
            pass

    def read(self):
        """Takes in what came; raises OSError when the pad is gone."""
        data = os.read(self.fd, EVENT.size * 64)
        if not data:
            raise OSError("closed")
        for _s, _us, kind, code, value in EVENT.iter_unpack(data[:len(data) // EVENT.size * EVENT.size]):
            if kind == EV_SYN and code == SYN_DROPPED:
                self.sync()
                return
            if kind in (EV_KEY, EV_ABS):
                self.heard = True
                self.state.event(kind, code, value)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


def merge(deck, deck_quiet, pads, handheld=False):
    """(pure) Everything held on any pad. Steam's virtual pad only counts for a pad that sends
    us nothing itself (Steam keeps it), and never for the Deck's own presses: Steam copies
    those too, under whatever button the game layout says. handheld: InputPlumber's pretend pad
    is read, so the silent built-in pad behind it is no reason to."""
    held = set(deck)
    real = [p for p in pads if not p.steam and not (handheld and p.built_in and not p.heard)]
    for p in real:
        held |= p.state.held
    if deck_quiet and any(not p.heard for p in real):
        for p in pads:
            if p.steam:
                held |= p.state.held
    return held


class PadReader(threading.Thread):
    """Reads the Deck and every other pad in the background; calls on_held(set) for every change."""

    def __init__(self, on_held, log=print):
        threading.Thread.__init__(self, daemon=True)
        self.on_held, self.log = on_held, log
        self.stopping = False
        self.hids = {}           # node -> HidPad (the Deck's own pad, a handheld's, Steam Controllers)
        self.pads = {}           # node -> Pad
        self.refused = set()
        self.last = None

    def names(self):
        """The controllers being read, for the panel."""
        hids = list(self.hids.values())
        # (a Steam Controller's receiver is there without one: named once it has said something)
        out = [h.name for h in hids if h.kind in ("deck", "handheld") or h.heard]
        handheld = any(h.kind == "handheld" for h in hids)
        out += [p.name for p in list(self.pads.values()) if not p.steam and not (handheld and p.built_in and not p.heard)]
        return list(dict.fromkeys(out))

    def scan(self):
        """Opens what was plugged in since the last look."""
        found, hids = find_pads(), find_hid()
        self.refused &= {f[0] for f in found + hids}
        for info in hids:
            if info[0] in self.hids:
                continue
            try:
                self.hids[info[0]] = HidPad(*info)
                self.refused.discard(info[0])
                self.log("controller: reading %s (%s, %s)" % (info[0], info[2], info[1]))
            except OSError as err:
                if info[0] not in self.refused:
                    self.refused.add(info[0])
                    self.log("controller: can't open %s (%s)" % (info[0], err))
        for info in found:
            if info[0] in self.pads:
                continue
            try:
                self.pads[info[0]] = Pad(*info)
                self.refused.discard(info[0])
                self.log("controller: reading %s (%s %04x:%04x)" % (info[0], info[3], info[1], info[2]))
            except OSError as err:
                if info[0] not in self.refused:
                    self.refused.add(info[0])
                    self.log("controller: can't open %s (%s)" % (info[0], err))

    def run(self):
        looked = None
        while not self.stopping:
            if looked is None or time.monotonic() - looked > 2:
                self.scan()
                looked = time.monotonic()
            by_fd = {p.fd: p for p in list(self.pads.values()) + list(self.hids.values())}
            if not by_fd:
                time.sleep(0.5)
                continue
            # (a real pad is looked at before Steam's copy of it)
            ready = sorted(select.select(list(by_fd), [], [], 0.25)[0], key=lambda fd: getattr(by_fd[fd], "steam", False))
            for fd in ready:
                pad = by_fd[fd]
                try:
                    pad.read()
                except BlockingIOError:
                    pass
                except OSError as err:
                    self.log("controller: lost %s (%s)" % (pad.name, err))
                    pad.close()
                    (self.hids if isinstance(pad, HidPad) else self.pads).pop(pad.node)
            hids = list(self.hids.values())
            held = merge(set().union(*(h.held for h in hids)), all(time.monotonic() - h.time > 0.5 for h in hids),
                         self.pads.values(), any(h.kind == "handheld" for h in hids))
            if held != self.last:
                self.last = held
                self.on_held(held)
        for pad in list(self.pads.values()) + list(self.hids.values()):
            pad.close()

    def stop(self):
        self.stopping = True
