"""Presses keys in the focused X window with XTEST (run as the player, not root).

    python3 xtest_keys.py enter|paste|escape [enter|paste|escape ...]
    python3 xtest_keys.py erase:12 -> 12 Backspaces (3.13)
    python3 xtest_keys.py press:shift+b -> that key (3.14)
    python3 xtest_keys.py letters -> types the line on stdin with real keys (3.16; exit 4: it can't)
    python3 xtest_keys.py slash   -> exit 0 when the / key needs no Shift (3.15)
    python3 xtest_keys.py focus   -> prints the focused window's class and name (3.10)

Uses the system's libX11 / libXtst through ctypes (no packages). Refuses when
no window has focus. Exit 0 = done, 2 = no display / focus, 3 = no XTEST.
"""
import ctypes
import ctypes.util
import json
import re
import sys
import time

KEYSYMS = {"enter": 0xFF0D, "escape": 0xFF1B, "backspace": 0xFF08, "control": 0xFFE3, "v": 0x0076,
           "ctrl": 0xFFE3, "shift": 0xFFE1, "alt": 0xFFE9}
PRESS = re.compile(r"press:(?:(?:ctrl|shift|alt)\+){0,3}[A-Za-z0-9_]{1,16}$")


class _ClassHint(ctypes.Structure):
    _fields_ = [("res_name", ctypes.c_char_p), ("res_class", ctypes.c_char_p)]


def focus_info():
    """'class|name' of the focused window (or the nearest parent that has them);
    exit 2 when there is no display / focus."""
    x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    x11.XGetClassHint.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_ClassHint)]
    x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
    x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                               ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return 2
    try:
        focus, revert = ctypes.c_ulong(0), ctypes.c_int(0)
        x11.XGetInputFocus(dpy, ctypes.byref(focus), ctypes.byref(revert))
        win = focus.value
        if win in (0, 1):
            return 2
        for _ in range(8):
            hint, name = _ClassHint(), ctypes.c_char_p()
            got = x11.XGetClassHint(dpy, win, ctypes.byref(hint))
            x11.XFetchName(dpy, win, ctypes.byref(name))
            cls = (hint.res_class or b"").decode(errors="replace") if got else ""
            title = (name.value or b"").decode(errors="replace")
            if cls or title:
                print("%s|%s" % (cls, title))
                return 0
            root, parent, kids, n = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p(), ctypes.c_uint()
            if not x11.XQueryTree(dpy, win, ctypes.byref(root), ctypes.byref(parent), ctypes.byref(kids), ctypes.byref(n)):
                break
            if not parent.value or parent.value == root.value:
                break
            win = parent.value
        print("|")
        return 0
    finally:
        x11.XCloseDisplay(dpy)


def slash_plain():
    """0 when the keyboard's / key types it without Shift."""
    x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XKeysymToKeycode.restype = ctypes.c_ubyte
    x11.XKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int]
    x11.XKeycodeToKeysym.restype = ctypes.c_ulong
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return 2
    code = x11.XKeysymToKeycode(dpy, 0x2F)
    return 0 if code and x11.XKeycodeToKeysym(dpy, code, 0) == 0x2F else 1


def main(actions, line=None):
    """line: [[ways to type a letter], ...] (core.letter_choices), typed after the actions."""
    x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    try:
        xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
    except OSError:
        return 3
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XKeysymToKeycode.restype = ctypes.c_ubyte
    x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
    x11.XStringToKeysym.restype = ctypes.c_ulong
    x11.XGetInputFocus.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int)]
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XFlush.argtypes = x11.XSync.argtypes = [ctypes.c_void_p]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    xt.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
    dpy = x11.XOpenDisplay(None)
    if not dpy:
        return 2
    try:
        focus, revert = ctypes.c_ulong(0), ctypes.c_int(0)
        x11.XGetInputFocus(dpy, ctypes.byref(focus), ctypes.byref(revert))
        if focus.value in (0, 1) or focus.value == x11.XDefaultRootWindow(dpy):
            return 2

        def key(sym, down):
            code = KEYSYMS.get(sym) or x11.XStringToKeysym(sym.encode())
            xt.XTestFakeKeyEvent(dpy, x11.XKeysymToKeycode(dpy, code), 1 if down else 0, 0)
            x11.XFlush(dpy)

        for act in actions:
            if act == "paste":
                key("control", True)
                key("v", True)
                time.sleep(0.03)
                key("v", False)
                key("control", False)
            elif act.startswith("press:"):
                names = act[6:].split("+")
                for n in names:
                    key(n, True)
                    time.sleep(0.03)
                for n in reversed(names):
                    key(n, False)
            elif act.startswith("erase:"):
                for _ in range(int(act[6:])):
                    key("backspace", True)
                    key("backspace", False)
                    time.sleep(0.002)
            else:
                key(act, True)
                time.sleep(0.03)
                key(act, False)
            x11.XSync(dpy, 0)
            time.sleep(0.05)
        return letters(x11, xt, dpy, line) if line else 0
    finally:
        x11.XCloseDisplay(dpy)


def letters(x11, xt, dpy, line):
    """Every letter with its own key press, which a streaming app (Moonlight) passes on."""
    x11.XKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int]
    x11.XKeycodeToKeysym.restype = ctypes.c_ulong
    x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7

    def key_of(ch):
        sym = ord(ch) if ord(ch) < 0x100 else 0x01000000 + ord(ch)
        code = x11.XKeysymToKeycode(dpy, sym)
        for shift in (0, 1):
            if code and x11.XKeycodeToKeysym(dpy, code, shift) == sym:
                return code, shift
        return None

    keys = []
    for ways in line:
        got = next((k for k in ([key_of(c) for c in w] for w in ways) if all(k)), None)
        if got is None:
            return 4
        keys += zip(got, next(w for w in ways if all(key_of(c) for c in w)))
    w, n, mask = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_uint()
    x11.XQueryPointer(dpy, x11.XDefaultRootWindow(dpy), *[ctypes.byref(v) for v in (w, w, n, n, n, n, mask)])
    caps = mask.value & 2
    shift_key = x11.XKeysymToKeycode(dpy, KEYSYMS["shift"])
    for (code, shift), ch in keys:
        shift ^= bool(caps and ch.isalpha())
        for down in (1, 0):
            for k in ([shift_key] if shift else []) + [code] if down else [code] + ([shift_key] if shift else []):
                xt.XTestFakeKeyEvent(dpy, k, down, 0)
            x11.XFlush(dpy)
            time.sleep(0.003)
    x11.XSync(dpy, 0)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["letters"]:
        sys.exit(main([], json.loads(sys.stdin.read())))
    if sys.argv[1:2] == ["slash"]:
        sys.exit(slash_plain())
    if sys.argv[1:2] == ["focus"]:
        sys.exit(focus_info())
    sys.exit(main([a for a in sys.argv[1:] if a in ("enter", "paste", "escape") or a[:6] == "erase:" and a[6:].isdigit() or PRESS.match(a)]))
