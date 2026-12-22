"""Back buttons the Steam Input way (3.11, owner 12-17: "as many steam input features as possible").

One back button can send:
  tap     its key (as before: down while held, unless long / double are set too)
  long    another key once it's held past long_ms (held until let go)
  double  another key on a quick second press (held while that press is held)
  toggle  press once = key held down, press again = let go
and two back buttons pressed together (a chord) can send a key of their own.

Every output is ONE key for ONE press - no repeats, no timed strings of keys
(Blizzard's rules: no automation). Each key is set up in Controller Forever as
a back button slot (L4, E1, G2...).

Pure and driven by the clock it's given (button(..., now) / tick(now)), so it
is tested without a controller; send(key, down) does the pressing.
"""

TAP_HOLD = 0.04       # s a tap's key stays down (a frame or two in game)
LONG_MS = 400         # default long press time
DOUBLE_MS = 250       # default gap for a double press
CHORD_MS = 60         # two buttons this close together = a chord


def match_entry(entries, guid, model, button):
    """The entry for this button: same controller first, else (3.11: the same pad
    gets another id over Bluetooth / USB) the same kind of controller."""
    for b in entries:
        if b.get("guid") == guid and b.get("button") == button:
            return b
    for b in entries:
        if model and b.get("device") == model and b.get("button") == button:
            return b
    return None


def match_chord(chords, guid, model, a, b):
    pair = {a, b}
    for c in chords or []:
        if set(c.get("buttons", [])) == pair and (c.get("guid") == guid or (model and c.get("device") == model)):
            return c
    return None


def in_chord(chords, guid, model, button):
    return any(button in c.get("buttons", []) and (c.get("guid") == guid or (model and c.get("device") == model))
               for c in chords or [])


class Binds:
    def __init__(self, config, send):
        self.config = config
        self.send = send
        self.state = {}     # (guid, button) -> what that button is doing
        self.timers = []    # [(when, what, spot)]
        self.toggled = {}   # key -> True while a toggle holds it
        self.ups = []       # [(when, key)] taps letting go

    # -- settings
    def times(self):
        c = self.config
        return (c.get("long_ms", LONG_MS) / 1000.0, c.get("double_ms", DOUBLE_MS) / 1000.0,
                c.get("chord_ms", CHORD_MS) / 1000.0)

    def entry(self, guid, model, button):
        return match_entry(self.config.get("buttons", []), guid, model, button)

    # -- the pressing
    def _down(self, key):
        if key:
            self.send(key, True)

    def _up(self, key):
        if key:
            self.send(key, False)

    def _tap(self, key, now):
        if key:
            self.send(key, True)
            self.ups.append((now + TAP_HOLD, key))

    # -- events
    def button(self, guid, button, down, now, model=None):
        """A button going down / up. Returns the key it pressed now (or None)."""
        if not self.config.get("enabled", True):
            return None
        spot = (guid, button)
        e = self.entry(guid, model, button)
        chords = self.config.get("chords", [])
        if down:
            if spot in self.state and self.state[spot].get("held"):
                return None
            # (a second button of a chord inside the chord gap)
            for other, st in list(self.state.items()):
                if other[0] == guid and other != spot and st.get("phase") == "chordwait" and now - st["t"] <= self.times()[2]:
                    c = match_chord(chords, guid, model, other[1], button)
                    if c:
                        self.state[other] = {"phase": "chord", "held": True, "key": c["key"], "pair": spot}
                        self.state[spot] = {"phase": "chord", "held": True, "key": c["key"], "pair": other}
                        self._down(c["key"])
                        return c["key"]
            if e is None and not in_chord(chords, guid, model, button):
                return None
            if in_chord(chords, guid, model, button):
                self.state[spot] = {"phase": "chordwait", "held": True, "t": now, "e": e, "model": model}
                return None
            return self._start(spot, e, now)
        st = self.state.get(spot)
        if not st:
            return None
        st["held"] = False
        phase = st.get("phase")
        if phase == "chord":
            other = st.get("pair")
            if other in self.state and self.state[other].get("held"):
                return None  # (the key goes up when both are let go)
            self._up(st["key"])
            self.state.pop(spot, None)
            self.state.pop(other, None)
            return None
        if phase == "chordwait":
            # (let go before the gap ended: a plain press of its own)
            e = st.get("e")
            self.state.pop(spot, None)
            if e is not None:
                self._start(spot, e, st["t"])
                return self.button(guid, button, False, now, model)
            return None
        return self._release(spot, st, now)

    def _start(self, spot, e, now):
        long_s, double_s, _ = self.times()
        tap, lng, dbl = e.get("key"), e.get("long_key"), e.get("double_key")
        st = self.state.get(spot)
        # (a second press while the first waits to see if it's a double)
        if st and st.get("phase") == "waitdouble" and now - st["t"] <= double_s and dbl:
            self.state[spot] = {"phase": "double", "held": True, "key": dbl}
            self._down(dbl)
            return dbl
        if st and st.get("phase") == "waitdouble":
            self._tap(st.get("tapkey"), now)  # (too slow: the first one was a tap)
        if e.get("toggle") and not lng and not dbl:
            if self.toggled.get(tap):
                self.toggled.pop(tap, None)
                self._up(tap)
            else:
                self.toggled[tap] = True
                self._down(tap)
            self.state[spot] = {"phase": "toggle", "held": True}
            return tap
        if not lng and not dbl:
            self.state[spot] = {"phase": "plain", "held": True, "key": tap}
            self._down(tap)
            return tap
        self.state[spot] = {"phase": "decide", "held": True, "t": now, "e": e}
        if lng:
            self.timers.append((now + long_s, "long", spot))
        return None

    def _release(self, spot, st, now):
        phase = st.get("phase")
        if phase in ("plain", "long", "double"):
            self._up(st.get("key"))
            self.state.pop(spot, None)
        elif phase == "toggle":
            self.state.pop(spot, None)
        elif phase == "decide":
            e = st["e"]
            if e.get("double_key"):
                self.state[spot] = {"phase": "waitdouble", "held": False, "t": now, "tapkey": e.get("key")}
                self.timers.append((now + self.times()[1], "double", spot))
            else:
                self._tap(e.get("key"), now)
                self.state.pop(spot, None)
        return None

    def tick(self, now):
        """Runs what's due: long presses, taps that weren't doubles, taps letting go,
        chord gaps that ran out. Returns the keys pressed."""
        pressed = []
        for when, key in [u for u in self.ups if u[0] <= now]:
            self.ups.remove((when, key))
            self._up(key)
        due = [t for t in self.timers if t[0] <= now]
        self.timers = [t for t in self.timers if t[0] > now]
        for when, what, spot in due:
            st = self.state.get(spot)
            if not st:
                continue
            if what == "long" and st.get("phase") == "decide" and st.get("held"):
                key = st["e"].get("long_key")
                self.state[spot] = {"phase": "long", "held": True, "key": key}
                self._down(key)
                pressed.append(key)
            elif what == "double" and st.get("phase") == "waitdouble":
                self._tap(st.get("tapkey"), now)
                pressed.append(st.get("tapkey"))
                self.state.pop(spot, None)
        _, _, chord_s = self.times()
        for spot, st in list(self.state.items()):
            if st.get("phase") == "chordwait" and now - st["t"] > chord_s:
                e = st.get("e")
                self.state.pop(spot, None)
                if e is not None:
                    k = self._start(spot, e, st["t"])
                    if k:
                        pressed.append(k)
        return pressed

    def busy(self):
        """Something waits on the clock (the reader should look again soon)."""
        return bool(self.timers or self.ups or any(s.get("phase") == "chordwait" for s in self.state.values()))

    def release_device(self, guid):
        for spot in [s for s in self.state if s[0] == guid]:
            st = self.state.pop(spot)
            if st.get("phase") in ("plain", "long", "double", "chord"):
                self._up(st.get("key"))

    def release_all(self):
        for spot in list(self.state):
            st = self.state.pop(spot)
            if st.get("phase") in ("plain", "long", "double", "chord"):
                self._up(st.get("key"))
        for key in list(self.toggled):
            self._up(key)
        self.toggled.clear()
        for _, key in self.ups:
            self._up(key)
        self.ups = []
        self.timers = []


def outputs(config):
    """(pure) Every key the back buttons send, with the CF slot it's set up as: [(key, slot, what)]."""
    out = []
    for b in config.get("buttons", []):
        out.append((b.get("key"), b.get("name"), "%s%s" % (b.get("name"), " (toggle)" if b.get("toggle") else "")))
        if b.get("long_key"):
            out.append((b["long_key"], b.get("long_name"), "%s long press" % b.get("name")))
        if b.get("double_key"):
            out.append((b["double_key"], b.get("double_name"), "%s double press" % b.get("name")))
    for c in config.get("chords", []):
        out.append((c.get("key"), c.get("name"), "%s together" % " + ".join(c.get("labels", []))))
    return out


def used_keys(config):
    return {k for k, _, _ in outputs(config) if k}


def used_slots(config):
    return {s for _, s, _ in outputs(config) if s}


# -- editing (pure)
def free_key(config, taken=()):
    import cf_backbuttons_core as core
    used = used_keys(config) | set(taken)
    if config.get("talk_hush"):
        used.add(config.get("talk_hush_key"))  # (3.13: Discord's Push to Mute listens to that one)
    for k in core.KEY_ORDER:
        if k not in used:
            return k
    return None


def free_slots(config, keep=()):
    import cf_backbuttons_core as core
    used = used_slots(config) - set(k for k in keep if k)
    return [n for n in core.BUTTON_NAMES if n not in used]


def set_extra(config, entry, what, slot):
    """Sets a back button's long / double press to a CF slot (None / "Off" = none).
    Keeps its key if the slot stays, else takes the next free key. Returns False
    when every key is in use."""
    kk, nk = what + "_key", what + "_name"
    if not slot or slot == "Off":
        entry.pop(kk, None)
        entry.pop(nk, None)
        return True
    if entry.get(nk) == slot and entry.get(kk):
        return True
    old = entry.pop(kk, None)
    entry.pop(nk, None)
    key = free_key(config) or old
    if not key:
        return False
    entry[kk], entry[nk] = key, slot
    return True


def add_chord(config, guid, device, buttons, labels, slot):
    key = free_key(config)
    if not key:
        return None
    config.setdefault("chords", [])
    config["chords"] = [c for c in config["chords"] if set(c.get("buttons", [])) != set(buttons) or c.get("guid") != guid]
    c = {"guid": guid, "device": device, "buttons": list(buttons), "labels": list(labels), "key": key, "name": slot}
    config["chords"].append(c)
    return c


def remove_chord(config, index):
    if 0 <= index < len(config.get("chords", [])):
        config["chords"].pop(index)


def wizard_next(config, order=("L4", "R4", "L5", "R5")):
    """(pure) The paddle names still to set up, in order."""
    have = {b.get("name") for b in config.get("buttons", [])}
    return [n for n in order if n not in have]
