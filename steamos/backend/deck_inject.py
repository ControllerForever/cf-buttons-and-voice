"""Puts a line into WoW chat on SteamOS: Enter, paste, Enter.

The text goes on the clipboard (x_clip.py) and is pasted with Ctrl+V, both run
as the player on the game's display (gamescope's Xwayland, DISPLAY=:1, in
Game Mode). Pasting avoids keyboard-layout problems. Proton reads the
clipboard a moment after Ctrl+V, so the old clipboard is put back only after
0.3 s (the timing Decktation found).
"""
import os
import subprocess
import sys
import time

import deck_session

HERE = os.path.dirname(os.path.abspath(__file__))


def _run_as(user, args, data=None, timeout=3):
    uid, gid, _home, _name = user
    kw = {}
    if os.geteuid() == 0 and uid:
        kw = dict(user=uid, group=gid, extra_groups=[])
    return subprocess.run(args, input=data, capture_output=True, timeout=timeout,
                          env=deck_session.user_env(user), **kw)


def _py():
    py = os.environ.get("CFV_SYSTEM_PYTHON") or "/usr/bin/python3"
    return py if os.path.exists(py) else sys.executable


def _keys(user, *actions, data=None):
    """XTEST key presses in the focused window (run as the player). False: that line can't be typed."""
    r = _run_as(user, [_py(), "-I", os.path.join(HERE, "xtest_keys.py")] + list(actions), data, timeout=10)
    if r.returncode == 4:
        return False
    if r.returncode == 2:
        raise RuntimeError("no game window has focus (is WoW in front?)")
    if r.returncode:
        raise RuntimeError("keys failed (%d): %s" % (r.returncode, r.stderr.decode(errors="replace")[-200:]))


def _get_clip(user):
    try:
        r = _run_as(user, [_py(), "-I", os.path.join(HERE, "x_clip.py"), "get"])
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def _set_clip(user, data, seconds=3600):
    """Owns the clipboard with `data` (a helper keeps serving it, as xclip does)."""
    uid, gid, _h, _n = user
    kw = dict(user=uid, group=gid, extra_groups=[]) if os.geteuid() == 0 and uid else {}
    p = subprocess.Popen([_py(), "-I", os.path.join(HERE, "x_clip.py"), "serve", str(seconds)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         env=deck_session.user_env(user), start_new_session=True, **kw)
    p.stdin.write(data)
    p.stdin.close()
    if p.stdout.readline().strip() != b"OWNED":
        raise RuntimeError("couldn't take the clipboard")


def _user():
    user = deck_session.session_user()
    if not user:
        raise RuntimeError("no player session found")
    if not deck_session.game_display(user[0]):
        raise RuntimeError("no game display found")
    return user


def keys(*actions):
    """Presses keys in the game: "enter", "escape", "paste", "erase:12", "press:shift+b"."""
    _keys(_user(), *actions)


def paste(line, log=print):
    """Puts `line` in the open chat box (clipboard + Ctrl+V); the old clipboard comes back after."""
    user = _user()
    if any(ord(c) < 32 for c in line):
        raise ValueError("control characters in the line")
    old = _get_clip(user)
    payload = line.encode("utf-8")
    _set_clip(user, payload)
    _keys(user, "paste")
    time.sleep(0.3)  # (Proton reads the clipboard a moment after Ctrl+V)
    if old is not None:
        cur = _get_clip(user)
        if cur == payload:
            _set_clip(user, old)
    log("pasted a line (%d chars)" % len(line))


def letters(line, log=print):
    """(3.16, bowdy.1337: over Moonlight the PC pasted its own clipboard) Types `line` with real key presses.
    One the keyboard can't type (another alphabet) is pasted."""
    import json
    import cf_backbuttons_core as core
    if any(ord(c) < 32 for c in line):
        raise ValueError("control characters in the line")
    if _keys(_user(), "letters", data=json.dumps(core.letter_choices(line)).encode()) is False:
        log("this keyboard can't type that line: pasted")
        return paste(line, log)
    log("typed a line (%d chars)" % len(line))


def slash_key():
    """(3.15) The "/" key types a plain / on this keyboard (a German one needs Shift)."""
    global _slash
    if _slash is None:
        try:
            _slash = _run_as(_user(), [_py(), "-I", os.path.join(HERE, "xtest_keys.py"), "slash"], timeout=3).returncode == 0
        except Exception:
            return False
    return _slash


_slash = None


def front_window():
    """(class, title) of the focused window on the game's display, or None if it can't be read."""
    try:
        r = _run_as(_user(), [_py(), "-I", os.path.join(HERE, "xtest_keys.py"), "focus"], timeout=3)
        if r.returncode:
            return None
        cls, _, title = r.stdout.decode(errors="replace").strip().partition("|")
        return cls, title
    except Exception:
        return None


def wow_in_front():
    """(3.10: Only type into WoW) WoW has focus. When the window can't be read
    (Game Mode may show none), it counts as WoW: only another app we can see
    (Discord, a browser in Desktop Mode) stops the typing."""
    got = front_window()
    if not got or not (got[0] or got[1]):
        return True
    import cf_backbuttons_core as core
    cls, title = got
    return (core.is_wow_window(cls if cls.lower().endswith(".exe") else "", title)
            or "wow" in cls.lower() or "world of warcraft" in title.lower())


def say(line, send=True, close=False, log=print):
    """Opens chat, pastes `line`, and sends it (or leaves it to check)."""
    keys("enter")
    time.sleep(0.1)  # (chat box open before the paste)
    paste(line, log)
    if send:
        keys("enter")
        if close:
            time.sleep(0.12)
            keys("escape")
