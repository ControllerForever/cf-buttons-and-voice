"""A stand-in for WoW's chat box on X11 (tests only, no packages).

Opens a window, takes focus, and logs what arrives: ENTER / ESCAPE key
presses, and on Ctrl+V it asks for the CLIPBOARD (like a game does) and logs
PASTE <text>. Lines go to the file given as argv[1]. Quits after argv[2] s.
"""
import ctypes
import ctypes.util
import sys
import time

x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
x.XOpenDisplay.restype = ctypes.c_void_p
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
for f in ("XDefaultRootWindow", "XInternAtom", "XCreateSimpleWindow"):
    getattr(x, f).restype = ctypes.c_ulong
x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                                  ctypes.c_uint, ctypes.c_uint, ctypes.c_ulong, ctypes.c_ulong]
x.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
x.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
x.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
x.XPending.argtypes = [ctypes.c_void_p]
x.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
x.XLookupKeysym.argtypes = [ctypes.c_void_p, ctypes.c_int]
x.XLookupKeysym.restype = ctypes.c_ulong
x.XConvertSelection.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
x.XGetWindowProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_long, ctypes.c_long, ctypes.c_int,
                                 ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                                 ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                                 ctypes.POINTER(ctypes.c_void_p)]
x.XFlush.argtypes = [ctypes.c_void_p]
x.XStoreName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_char_p]

KeyPress, SelectionNotify, MapNotify = 2, 31, 19
ControlMask = 1 << 2


class XKeyEvent(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
                ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("x_root", ctypes.c_int), ("y_root", ctypes.c_int), ("state", ctypes.c_uint),
                ("keycode", ctypes.c_uint), ("same_screen", ctypes.c_int)]


class XEvent(ctypes.Union):
    _fields_ = [("type", ctypes.c_int), ("xkey", XKeyEvent), ("pad", ctypes.c_long * 24)]


def main(out, seconds):
    d = x.XOpenDisplay(None)
    root = x.XDefaultRootWindow(d)
    w = x.XCreateSimpleWindow(d, root, 40, 40, 420, 120, 1, 0, 0xffffff)
    x.XStoreName(d, w, b"fake WoW chat")
    x.XSelectInput(d, w, (1 << 0) | (1 << 17) | (1 << 15))  # KeyPress | StructureNotify | Visibility
    x.XMapRaised(d, w)
    x.XFlush(d)
    clip, utf8, prop = (x.XInternAtom(d, n, 0) for n in (b"CLIPBOARD", b"UTF8_STRING", b"FAKECHAT_PASTE"))
    log = open(out, "w", buffering=1)
    ev = XEvent()
    end = time.time() + seconds
    focused = False
    while time.time() < end:
        while x.XPending(d):
            x.XNextEvent(d, ctypes.byref(ev))
            if ev.type == MapNotify and not focused:
                x.XSetInputFocus(d, w, 1, 0)
                focused = True
                log.write("READY\n")
            elif ev.type == KeyPress:
                sym = x.XLookupKeysym(ctypes.byref(ev.xkey), 0)
                if sym == 0xFF0D:
                    log.write("ENTER\n")
                elif sym == 0xFF1B:
                    log.write("ESCAPE\n")
                elif sym == 0x76 and ev.xkey.state & ControlMask:
                    x.XConvertSelection(d, clip, utf8, prop, w, 0)
                    x.XFlush(d)
                elif sym < 0xFFE1 or sym > 0xFFEE:  # (3.14: any other key, with shift / ctrl / alt)
                    log.write("KEY %s%s%s%x\n" % ("shift+" if ev.xkey.state & 1 else "", "ctrl+" if ev.xkey.state & 4 else "",
                                                 "alt+" if ev.xkey.state & 8 else "", sym))
            elif ev.type == SelectionNotify:
                t, fmt, n, left = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong()
                data = ctypes.c_void_p()
                x.XGetWindowProperty(d, w, prop, 0, 65536, 1, 0, ctypes.byref(t), ctypes.byref(fmt),
                                     ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
                text = ctypes.string_at(data, n.value).decode("utf-8", "replace") if data.value else ""
                log.write("PASTE %s\n" % text)
        time.sleep(0.01)


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
