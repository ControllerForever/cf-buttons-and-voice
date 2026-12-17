"""Gyro aim + controller battery (3.11, owner 12-17: gyro without Steam, for the Healing Stick).

Reads the controller's motion sensor straight from its HID reports (DualSense, DualSense Edge,
DualShock 4, Switch Pro) and moves the mouse by how far you turn it - what Steam Input's
"Gyro to Mouse" does. The same reports carry the battery level.

  parse(kind, report)    (pure) -> {"gyro": (pitch, yaw, roll) deg/s, "battery": %, "charging": bool}
  Gyro(config, ...)      a thread: finds the pad, reads it, moves the mouse while gyro is on.

Turning, not a string of key presses: the mouse moves only as far as the hand turns."""
import struct
import sys
import threading
import time

# (vendor, product) -> kind
PADS = {(0x054C, 0x0CE6): "ds5", (0x054C, 0x0DF2): "ds5", (0x054C, 0x05C4): "ds4", (0x054C, 0x09CC): "ds4",
        (0x054C, 0x0BA0): "ds4", (0x057E, 0x2009): "switch"}
NAMES = {"ds5": "DualSense", "ds4": "DualShock 4", "switch": "Switch Pro Controller"}
# raw units per degree a second (all three run at +-2000 deg/s)
PER_DEG = {"ds5": 16.384, "ds4": 16.384, "switch": 14.247}
MODES = [("off", "Off"), ("always", "Always on"), ("rt", "While RT is held"), ("lt", "While LT is held"),
         ("button", "While a button is held"), ("toggle", "A button turns it on / off")]


def _i16(r, at):
    return struct.unpack_from("<h", bytes(r), at)[0]


def parse(kind, report):
    """(pure) One input report -> gyro in deg/s (pitch, yaw, roll as the pad lies in your hands),
    battery % and charging. None when it isn't a report with motion in it."""
    r = bytes(report)
    if not r:
        return None
    rid = r[0]
    if kind == "ds5":
        if rid == 0x01 and len(r) >= 54:
            off = 0
        elif rid == 0x31 and len(r) >= 55:
            off = 1
        else:
            return None
        g = [_i16(r, 16 + off + 2 * i) / PER_DEG["ds5"] for i in range(3)]
        st = r[53 + off]
        level, state = st & 0x0F, st >> 4
        return {"gyro": (g[0], g[1], g[2]), "battery": min(100, level * 10 + 5) if state != 2 else 100,
                "charging": state in (1, 2)}
    if kind == "ds4":
        if rid == 0x01 and len(r) >= 31:
            off = 0
        elif rid == 0x11 and len(r) >= 33:
            off = 2
        else:
            return None
        g = [_i16(r, 13 + off + 2 * i) / PER_DEG["ds4"] for i in range(3)]
        st = r[30 + off]
        cable, level = bool(st & 0x10), st & 0x0F
        pct = min(100, level * 10) if cable else min(100, level * 10 + 5)
        return {"gyro": (g[0], g[1], g[2]), "battery": pct, "charging": cable and level < 11}
    if kind == "switch":
        if rid != 0x30 or len(r) < 25:
            return None
        # (sensor axes: x = roll, y = pitch, z = yaw)
        gx, gy, gz = (_i16(r, 19 + 2 * i) / PER_DEG["switch"] for i in range(3))
        b = r[2]
        # (pitch flipped: checked on the owner's Switch Pro 12-17, up / down felt inverted)
        return {"gyro": (-gy, gz, gx), "battery": {8: 100, 6: 70, 4: 40, 2: 15, 0: 3}.get((b >> 5) << 1, None),
                "charging": bool(b & 0x10)}
    return None


def to_mouse(rate, dt, cfg, rest=(0.0, 0.0)):
    """(pure) deg/s for dt seconds -> whole mouse pixels (dx, dy) + what's left over.
    cfg: gyro_speed (px per degree), gyro_axis ("yaw" turn / "roll" lean), gyro_invert_x / _y, gyro_still (deg/s)."""
    pitch, yaw, roll = rate
    turn = yaw if cfg.get("gyro_axis", "yaw") == "yaw" else roll
    still = cfg.get("gyro_still", 0.6)
    speed = cfg.get("gyro_speed", 8.0)
    fx = 0.0 if abs(turn) < still else -turn * dt * speed
    fy = 0.0 if abs(pitch) < still else -pitch * dt * speed
    if cfg.get("gyro_invert_x"):
        fx = -fx
    if cfg.get("gyro_invert_y"):
        fy = -fy
    fx += rest[0]
    fy += rest[1]
    dx, dy = int(fx), int(fy)
    return dx, dy, (fx - dx, fy - dy)


class Bias:
    """Sensor drift: learnt while the pad lies still (and by Calibrate)."""

    def __init__(self):
        self.value = (0.0, 0.0, 0.0)
        self.samples = []
        self.still_since = None

    def feed(self, raw, now, force=False):
        moving = max(abs(raw[i] - self.value[i]) for i in range(3)) > 2.5
        if moving and not force:
            self.samples, self.still_since = [], None
            return
        if self.still_since is None:
            self.still_since = now
        self.samples.append(raw)
        if (force or now - self.still_since > 1.0) and len(self.samples) >= 30:
            n = len(self.samples)
            self.value = tuple(sum(s[i] for s in self.samples) / n for i in range(3))
            self.samples, self.still_since = [], now

    def apply(self, raw):
        return tuple(raw[i] - self.value[i] for i in range(3))


def find_pads():
    """[(kind, info)] of motion controllers plugged in / paired."""
    try:
        import hid
    except Exception:
        return []
    out, seen = [], set()
    for d in hid.enumerate():
        kind = PADS.get((d.get("vendor_id"), d.get("product_id")))
        if kind and d.get("path") not in seen and (d.get("usage_page") in (1, None, 0) and d.get("usage") in (4, 5, None, 0)):
            seen.add(d.get("path"))
            out.append((kind, d))
    return out


def _switch_cmd(h, n, sub, arg=b""):
    neutral = bytes([0x00, 0x01, 0x40, 0x40, 0x00, 0x01, 0x40, 0x40])
    h.write(bytes([0x01, n & 0x0F]) + neutral + bytes([sub]) + arg)


def wake(kind, h, bluetooth):
    """Asks the pad for its full reports (with motion in them)."""
    try:
        if kind == "ds5" and bluetooth:
            h.get_feature_report(0x05, 41)
        elif kind == "ds4" and bluetooth:
            h.get_feature_report(0x02, 37)
        elif kind == "switch":
            if not bluetooth:
                for cmd in (b"\x80\x02", b"\x80\x04"):
                    h.write(cmd)
                    time.sleep(0.05)
            _switch_cmd(h, 1, 0x40, b"\x01")  # motion on
            time.sleep(0.05)
            _switch_cmd(h, 2, 0x03, b"\x30")  # full reports
    except Exception:
        pass


def xbox_battery():
    """Xbox pads (XInput, wireless only): [(slot, %, wired)]."""
    if sys.platform != "win32":
        return []
    import ctypes
    try:
        x = ctypes.windll.xinput1_4
    except OSError:
        return []

    class BAT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ubyte), ("level", ctypes.c_ubyte)]

    out = []
    for i in range(4):
        b = BAT()
        if x.XInputGetBatteryInformation(i, 0, ctypes.byref(b)) == 0 and b.type not in (0,):
            wired = b.type == 1
            out.append((i, None if wired else {0: 5, 1: 30, 2: 65, 3: 100}.get(b.level), wired))
    return out


def mouse_move(dx, dy):
    if sys.platform != "win32" or not (dx or dy):
        return 0
    import ctypes
    from ctypes import wintypes

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class INPUT(ctypes.Structure):
        # (no padding of our own: Windows wants exactly its INPUT size - 40 bytes on 64-bit -
        # else it refuses every move with error 87; found on the owner's Switch Pro 12-17)
        _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

    inp = INPUT(0, MOUSEINPUT(int(dx), int(dy), 0, 0x0001, 0, 0))
    return ctypes.windll.user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


class Gyro(threading.Thread):
    """Finds a motion pad, reads it, moves the mouse while gyro is on.
    is_on() says whether gyro should move now (mode, held button, WoW in front);
    battery / status are read by the window."""

    def __init__(self, config, is_on, move=mouse_move):
        super().__init__(daemon=True)
        self.config, self.is_on, self.move = config, is_on, move
        self.stopping = False
        self.status = "No motion controller found (DualSense, DualShock 4 or Switch Pro)."
        self.battery = None   # (name, %, charging)
        self.bias = Bias()
        self.calibrate_until = 0
        self.rate = (0.0, 0.0, 0.0)

    def calibrate(self):
        self.calibrate_until = time.time() + 1.5
        self.bias.samples, self.bias.still_since = [], None

    def run(self):
        while not self.stopping:
            pads = find_pads()
            if not pads:
                self.status = "No motion controller found (DualSense, DualShock 4 or Switch Pro)."
                self.battery = None
                time.sleep(3)
                continue
            kind, info = pads[0]
            try:
                self.read(kind, info)
            except Exception as err:
                self.status = "Lost the %s (%s) - looking again..." % (NAMES[kind], err)
            time.sleep(1)

    def read(self, kind, info):
        import hid
        h = hid.device()
        h.open_path(info["path"])
        try:
            bluetooth = (info.get("bus_type") == 2) or "{00001124" in str(info.get("path", "")).upper()
            # (a Switch pad is only asked for motion reports while gyro is on: Steam talks to it too)
            woken = False
            if kind != "switch" or self.config.get("gyro_mode", "off") != "off":
                wake(kind, h, bluetooth)
                woken = True
            h.set_nonblocking(False)
            self.status = "%s found%s." % (NAMES[kind], " (Bluetooth)" if bluetooth else "")
            last, rest, quiet = time.time(), (0.0, 0.0), 0
            while not self.stopping:
                if not woken and self.config.get("gyro_mode", "off") != "off":
                    wake(kind, h, bluetooth)
                    woken = True
                r = h.read(128, 200)
                if not r:
                    quiet += 1
                    if quiet > 15 and woken:
                        raise IOError("no reports")
                    continue
                quiet = 0
                p = parse(kind, r)
                if not p:
                    continue
                now = time.time()
                dt, last = min(now - last, 0.05), now
                if p.get("battery") is not None:
                    self.battery = (NAMES[kind], p["battery"], p.get("charging"))
                calibrating = now < self.calibrate_until
                self.bias.feed(p["gyro"], now, force=calibrating)
                rate = self.bias.apply(p["gyro"])
                self.rate = rate
                if calibrating or not self.is_on():
                    rest = (0.0, 0.0)
                    continue
                dx, dy, rest = to_mouse(rate, dt, self.config, rest)
                if dx or dy:
                    self.move(dx, dy)
        finally:
            try:
                h.close()
            except Exception:
                pass
