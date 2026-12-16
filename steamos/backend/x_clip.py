"""X11 clipboard without xclip (run as the player; libX11 through ctypes only).

    python3 x_clip.py get              -> prints the clipboard text (exit 1: none)
    python3 x_clip.py serve SECONDS    -> owns the clipboard with stdin's text; prints
                                          OWNED once it does, then serves paste requests
                                          until another program takes the clipboard or
                                          SECONDS pass
"""
import ctypes
import ctypes.util
import sys
import time

x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
P, UL, I = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int
x.XOpenDisplay.restype = P
x.XOpenDisplay.argtypes = [ctypes.c_char_p]
x.XDefaultRootWindow.argtypes = [P]
x.XDefaultRootWindow.restype = UL
x.XInternAtom.argtypes = [P, ctypes.c_char_p, I]
x.XInternAtom.restype = UL
x.XCreateSimpleWindow.argtypes = [P, UL, I, I, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, UL, UL]
x.XCreateSimpleWindow.restype = UL
x.XSetSelectionOwner.argtypes = [P, UL, UL, UL]
x.XGetSelectionOwner.argtypes = [P, UL]
x.XGetSelectionOwner.restype = UL
x.XConvertSelection.argtypes = [P, UL, UL, UL, UL, UL]
x.XPending.argtypes = [P]
x.XNextEvent.argtypes = [P, P]
x.XSendEvent.argtypes = [P, UL, I, ctypes.c_long, P]
x.XChangeProperty.argtypes = [P, UL, UL, UL, I, I, P, I]
x.XGetWindowProperty.argtypes = [P, UL, UL, ctypes.c_long, ctypes.c_long, I, UL, ctypes.POINTER(UL),
                                 ctypes.POINTER(I), ctypes.POINTER(UL), ctypes.POINTER(UL), ctypes.POINTER(P)]
x.XFlush.argtypes = x.XCloseDisplay.argtypes = [P]

SelectionClear, SelectionRequest, SelectionNotify = 29, 30, 31


class XSelectionRequestEvent(ctypes.Structure):
    _fields_ = [("type", I), ("serial", UL), ("send_event", I), ("display", P), ("owner", UL),
                ("requestor", UL), ("selection", UL), ("target", UL), ("property", UL), ("time", UL)]


class XSelectionEvent(ctypes.Structure):
    _fields_ = [("type", I), ("serial", UL), ("send_event", I), ("display", P), ("requestor", UL),
                ("selection", UL), ("target", UL), ("property", UL), ("time", UL)]


class XEvent(ctypes.Union):
    _fields_ = [("type", I), ("xselectionrequest", XSelectionRequestEvent), ("xselection", XSelectionEvent),
                ("pad", ctypes.c_long * 24)]


def setup():
    d = x.XOpenDisplay(None)
    if not d:
        sys.exit(2)
    w = x.XCreateSimpleWindow(d, x.XDefaultRootWindow(d), 0, 0, 1, 1, 0, 0, 0)
    atoms = {n: x.XInternAtom(d, n.encode(), 0) for n in
             ("CLIPBOARD", "UTF8_STRING", "STRING", "TEXT", "TARGETS", "ATOM", "CFV_CLIP")}
    return d, w, atoms


def get():
    d, w, a = setup()
    if not x.XGetSelectionOwner(d, a["CLIPBOARD"]):
        return 1
    x.XConvertSelection(d, a["CLIPBOARD"], a["UTF8_STRING"], a["CFV_CLIP"], w, 0)
    x.XFlush(d)
    ev, end = XEvent(), time.time() + 1.0
    while time.time() < end:
        while x.XPending(d):
            x.XNextEvent(d, ctypes.byref(ev))
            if ev.type == SelectionNotify:
                if not ev.xselection.property:
                    return 1
                t, fmt, n, left, data = UL(), I(), UL(), UL(), P()
                x.XGetWindowProperty(d, w, a["CFV_CLIP"], 0, 1 << 20, 1, 0, ctypes.byref(t), ctypes.byref(fmt),
                                     ctypes.byref(n), ctypes.byref(left), ctypes.byref(data))
                if not data.value:
                    return 1
                sys.stdout.buffer.write(ctypes.string_at(data, n.value))
                return 0
        time.sleep(0.01)
    return 1


def serve(seconds):
    text = sys.stdin.buffer.read()
    d, w, a = setup()
    x.XSetSelectionOwner(d, a["CLIPBOARD"], w, 0)
    x.XFlush(d)
    if x.XGetSelectionOwner(d, a["CLIPBOARD"]) != w:
        return 3
    sys.stdout.write("OWNED\n")
    sys.stdout.flush()
    buf = ctypes.create_string_buffer(text, len(text))
    targets = (UL * 4)(a["TARGETS"], a["UTF8_STRING"], a["STRING"], a["TEXT"])
    ev, end = XEvent(), time.time() + seconds
    while time.time() < end:
        while x.XPending(d):
            x.XNextEvent(d, ctypes.byref(ev))
            if ev.type == SelectionClear:
                return 0
            if ev.type != SelectionRequest:
                continue
            r = ev.xselectionrequest
            prop = r.property or r.target
            if r.target == a["TARGETS"]:
                x.XChangeProperty(d, r.requestor, prop, a["ATOM"], 32, 0, targets, 4)
            elif r.target in (a["UTF8_STRING"], a["STRING"], a["TEXT"]):
                x.XChangeProperty(d, r.requestor, prop, r.target, 8, 0, buf, len(text))
            else:
                prop = 0
            reply = XEvent()
            reply.xselection.type, reply.xselection.requestor = SelectionNotify, r.requestor
            reply.xselection.selection, reply.xselection.target = r.selection, r.target
            reply.xselection.property, reply.xselection.time = prop, r.time
            x.XSendEvent(d, r.requestor, 0, 0, ctypes.byref(reply))
            x.XFlush(d)
        time.sleep(0.01)
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["get"]:
        sys.exit(get())
    if sys.argv[1:2] == ["serve"]:
        sys.exit(serve(float(sys.argv[2]) if len(sys.argv) > 2 else 3600))
    sys.exit(2)
