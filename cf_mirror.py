"""Virtual controller (3.11, owner 12-17: "make a back button perform a modifier like RT+RB ... like
steam input"). WoW only takes LT / RT / LB / RB as modifiers from a CONTROLLER, and Windows has no way
for an app to press a controller button without a driver. So, the Steam Input way:

  - a virtual Xbox pad (ViGEmBus driver, through the vgamepad library) that WoW listens to,
  - every button, stick and trigger of your real pad copied onto it as it happens,
  - a back button set to "Acts as RT + RB" holds RT and RB on the virtual pad while you hold it,
  - the real pad hidden from WoW meanwhile (HidHide, cf_hide.py), or WoW would see two pads.

One press of a back button = those buttons held while it is held: no repeats, no timing tricks.

Pure parts (report building, acts_as names) are tested without the driver."""
import threading
import time

# SDL controller names -> Xbox button bits (XUSB_BUTTON)
BITS = {"dpup": 0x0001, "dpdown": 0x0002, "dpleft": 0x0004, "dpright": 0x0008, "start": 0x0010,
        "back": 0x0020, "leftstick": 0x0040, "rightstick": 0x0080, "leftshoulder": 0x0100,
        "rightshoulder": 0x0200, "guide": 0x0400, "a": 0x1000, "b": 0x2000, "x": 0x4000, "y": 0x8000}
HAT_TO = {1: "dpup", 2: "dpright", 4: "dpdown", 8: "dpleft"}
STICKS = ("leftx", "lefty", "rightx", "righty")
TRIGGERS = ("lefttrigger", "righttrigger")

# what a back button can act as (label, the pad parts it holds)
ACTS = [("", "Its own key", ()),
        ("lt", "LT", ("lefttrigger",)),
        ("rt", "RT", ("righttrigger",)),
        ("ltrt", "LT + RT", ("lefttrigger", "righttrigger")),
        ("lb", "LB", ("leftshoulder",)),
        ("rb", "RB", ("rightshoulder",)),
        ("lbrb", "LB + RB", ("leftshoulder", "rightshoulder")),
        ("ltlb", "LT + LB", ("lefttrigger", "leftshoulder")),
        ("rtrb", "RT + RB", ("righttrigger", "rightshoulder")),
        ("ltrb", "LT + RB", ("lefttrigger", "rightshoulder")),
        ("rtlb", "RT + LB", ("righttrigger", "leftshoulder"))]
ACT_PARTS = {k: parts for k, _, parts in ACTS}
ACT_LABEL = {k: label for k, label, _ in ACTS}


def stick(v):
    """(pure) SDL axis -1..1 -> Xbox stick -32768..32767."""
    v = max(-1.0, min(1.0, float(v)))
    return int(round(v * 32767)) if v >= 0 else int(round(v * 32768))


def trigger(v):
    """(pure) SDL trigger axis (-1 let go .. +1 full; some pads 0..1) -> 0..255."""
    v = max(-1.0, min(1.0, float(v)))
    return int(round((v + 1) / 2 * 255))


class State:
    """(pure) The real pad as last seen + what back buttons hold on top."""

    def __init__(self):
        self.buttons = set()   # SDL names held on the real pad
        self.axes = {}         # SDL axis name -> -1..1
        self.hat = 0
        self.forced = {}       # who -> set of SDL names (a back button acting as modifiers)

    def report(self):
        """-> (button bits, lt 0-255, rt 0-255, lx, ly, rx, ry) for the virtual pad."""
        held = set(self.buttons)
        for parts in self.forced.values():
            held |= set(parts)
        if self.hat in HAT_TO:
            held.add(HAT_TO[self.hat])
        bits = 0
        for name in held:
            bits |= BITS.get(name, 0)
        lt = trigger(self.axes.get("lefttrigger", -1.0))
        rt = trigger(self.axes.get("righttrigger", -1.0))
        if "lefttrigger" in held:
            lt = 255
        if "righttrigger" in held:
            rt = 255
        # (SDL: down is +y; Xbox: up is +y)
        return (bits, lt, rt, stick(self.axes.get("leftx", 0)), stick(-self.axes.get("lefty", 0)),
                stick(self.axes.get("rightx", 0)), stick(-self.axes.get("righty", 0)))


class Mirror:
    """The virtual pad. All calls are cheap; each change sends one report."""

    def __init__(self):
        self.state = State()
        self.pad = None
        self.lock = threading.Lock()
        self.started_at = 0.0
        self.problem = ""
        self.broken = False  # (the driver refused a report: the virtual pad is gone)
        self.last = None

    def start(self):
        try:
            import vgamepad
            self.pad = vgamepad.VX360Gamepad()
            self.started_at = time.time()
            self.problem, self.broken = "", False
            self.push(force=True)
            return True
        except Exception as err:
            self.pad = None
            self.problem = ("The virtual controller driver (ViGEmBus) isn't installed." if "ViGEm" in str(err)
                            or "vigem" in str(err).lower() else "Couldn't start the virtual controller: %s" % err)
            return False

    def stop(self):
        with self.lock:
            if self.pad is not None:
                try:
                    self.pad.reset()
                    self.pad.update()
                except Exception:
                    pass
                self.pad = None  # (vgamepad unplugs it when it's dropped)

    def on(self):
        return self.pad is not None

    def button(self, name, down):
        if name not in BITS and name not in TRIGGERS:
            return
        with self.lock:
            (self.state.buttons.add if down else self.state.buttons.discard)(name)
        self.push()

    def axis(self, name, value):
        with self.lock:
            self.state.axes[name] = value
        self.push()

    def hat(self, code):
        with self.lock:
            self.state.hat = code
        self.push()

    def hold(self, who, act, down):
        """A back button acting as modifiers: hold / let go of its parts."""
        with self.lock:
            if down and ACT_PARTS.get(act):
                self.state.forced[who] = ACT_PARTS[act]
            else:
                self.state.forced.pop(who, None)
        self.push()

    def release_all(self):
        with self.lock:
            self.state.forced.clear()
            self.state.buttons.clear()
            self.state.hat = 0
        self.push()

    def push(self, force=False):
        if self.pad is None:
            return
        with self.lock:
            rep = self.state.report()
            if rep == self.last and not force:
                return
            self.last = rep
            bits, lt, rt, lx, ly, rx, ry = rep
            try:
                r = self.pad.report
                r.wButtons = bits
                r.bLeftTrigger, r.bRightTrigger = lt, rt
                r.sThumbLX, r.sThumbLY, r.sThumbRX, r.sThumbRY = lx, ly, rx, ry
                self.pad.update()
            except Exception as err:
                self.problem = "Virtual controller stopped: %s" % err
                self.broken = True

    def works(self):
        """Asks the driver by sending the same report again (3.12.6)."""
        self.push(force=True)
        return self.on() and not self.broken
