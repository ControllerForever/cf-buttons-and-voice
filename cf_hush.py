"""(3.13, weakdayz in #cf-voice) Mutes you in Discord while CF Voice listens.

Windows can't mute the microphone for one program only (measured 12-21: muting one program's
recording session silences the microphone for every program), and Discord lets only approved partners
control it. So Discord's own "Push to Mute" keybind does it: a key no keyboard has (F20...) is
held down exactly as long as the microphone listens for CF Voice.

A key left down would leave the player muted, so if the app dies a waiting cmd.exe (cf_hide.Guard)
starts it once with --release-key, which only lets the key go.
"""
import os
import sys
import time

import cf_backbuttons_core as core

# the middle ones first: paddle programs and the app's own back buttons start at F13
KEYS = ["F20", "F19", "F21", "F18", "F22", "F17", "F23", "F16", "F24", "F15", "F14", "F13"]
LINGER = 0.25  # (the last word is still in the air when the button is let go)


def pick_key(config):
    """(pure) The key to hold: the one Discord was told about while nothing else uses it, else a free one."""
    import cf_binds
    used = cf_binds.used_keys(config)
    vks = {b.get("button") for b in list(config.get("buttons", [])) + list(config.get("talks", []))
           if b.get("guid") == core.KEYBOARD}
    free = [k for k in KEYS if k not in used and core.KEYS[k][0] not in vks]
    old = config.get("talk_hush_key")
    return old if old in free else free[0] if free else None


class Hush:
    """follow() is called over and over by the controller thread."""

    def __init__(self, send, guard=None, clock=time.monotonic):
        self.send, self.make_guard, self.clock = send, guard or start_guard, clock
        self.key = None      # the key held down now
        self.until = None    # let go of it then
        self.guard = None
        self.guard_key = None

    def follow(self, on, key, listening):
        want = key if on else None
        if want != self.guard_key:
            self.release()
            self.stand_down()
            if want:
                try:
                    self.guard = self.make_guard(want)
                except Exception as err:
                    core.note("Discord mute: no guard (%r)" % (err,))
                self.guard_key = want
        if want and listening:
            self.until = None
            if self.key is None:
                self.key = want
                self.send(want, True)
        elif self.key is not None:
            if self.until is None:
                self.until = self.clock() + LINGER
            if self.clock() >= self.until:
                self.release()

    def release(self):
        key, self.key, self.until = self.key, None, None
        if key is not None:
            self.send(key, False)

    def stand_down(self):
        guard, self.guard, self.guard_key = self.guard, None, None
        if guard is not None:
            guard.stand_down()

    def close(self):
        self.release()
        self.stand_down()


def start_guard(key):
    if sys.platform != "win32":
        return None
    import cf_hide
    me = [sys.executable] if getattr(sys, "frozen", False) else \
        [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "cf_backbuttons.py")]
    return cf_hide.Guard(me, ["--release-key", key])


def release_key(key):
    """--release-key F20: only lets the key go (run by the guard after a crash)."""
    if key in core.KEYS:
        core.windows_sender()(key, False)
