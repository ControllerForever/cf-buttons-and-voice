"""Controller brings WoW back: with Discord or a browser in front, a push of a stick or a button
press brings the WoW window to the front (Windows).

Only a fresh push counts: the stick has to have been near its middle since the last look, so a worn
stick that leans by itself never pulls you out of Discord. Talk buttons and back buttons don't count
either (you can talk into Discord). It changes which window is in front and sends nothing to WoW.
"""
import sys
import threading
import time

import cf_backbuttons_core as core

MODES = [("off", "Off"), ("discord", "From Discord"), ("browser", "From Discord or a browser"),
         ("any", "From any window")]
DISCORD = {"discord.exe", "discordptb.exe", "discordcanary.exe", "vesktop.exe"}
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe", "arc.exe",
            "zen.exe", "librewolf.exe", "waterfox.exe", "chromium.exe"}
PUSH, MIDDLE = 0.6, 0.3
STICKS = ("leftx", "lefty", "rightx", "righty")


def leaves(mode, exe):
    """(pure) A push on the controller may leave this program for WoW."""
    exe = str(exe or "").lower()
    if not exe or core.is_wow_exe(exe):
        return False
    return (mode == "any" or mode in ("discord", "browser") and exe in DISCORD
            or mode == "browser" and exe in BROWSERS)


def pick(windows, last):
    """(pure) Which WoW window: the one played last, else the topmost. windows = handles, topmost first."""
    return last if last in windows else windows[0] if windows else None


class Push:
    """Tells a real push of a stick from one that leans."""

    def __init__(self):
        self.at_rest = {}  # (pad, axis) -> it was near the middle since its last push

    def moved(self, pad, axis, value):
        at, v = (pad, axis), abs(value)
        if v < MIDDLE:
            self.at_rest[at] = True
        elif v >= PUSH and self.at_rest.get(at, True):
            self.at_rest[at] = False
            return True
        return False

    def gone(self, pad):
        self.at_rest = {k: v for k, v in self.at_rest.items() if k[0] != pad}


class Windows:
    """The few things asked of Windows."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        # (own copies: other parts of the app set other types on ctypes.windll's)
        self.u, self.k = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
        H, D, B = ctypes.c_void_p, wintypes.DWORD, wintypes.BOOL
        self.each = ctypes.WINFUNCTYPE(B, H, ctypes.c_ssize_t)
        for lib, name, res, args in (
                (self.u, "GetForegroundWindow", H, []), (self.u, "SetForegroundWindow", B, [H]),
                (self.u, "BringWindowToTop", B, [H]), (self.u, "IsIconic", B, [H]),
                (self.u, "IsWindowVisible", B, [H]), (self.u, "ShowWindowAsync", B, [H, ctypes.c_int]),
                (self.u, "GetWindowThreadProcessId", D, [H, ctypes.POINTER(D)]),
                (self.u, "AttachThreadInput", B, [D, D, B]), (self.u, "EnumWindows", B, [self.each, ctypes.c_ssize_t]),
                (self.u, "mouse_event", None, [D, D, D, D, ctypes.c_size_t]),
                (self.k, "GetCurrentThreadId", D, []), (self.k, "OpenProcess", H, [D, B, D]),
                (self.k, "CloseHandle", B, [H]),
                (self.k, "QueryFullProcessImageNameW", B, [H, D, wintypes.LPWSTR, ctypes.POINTER(D)])):
            f = getattr(lib, name)
            f.restype, f.argtypes = res, args

    def front(self):
        return self.u.GetForegroundWindow()

    def exe(self, hwnd):
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(hwnd, self.c.byref(pid))
        h = self.k.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf, size = self.c.create_unicode_buffer(520), self.w.DWORD(520)
            ok = self.k.QueryFullProcessImageNameW(h, 0, buf, self.c.byref(size))
            return buf.value.rsplit("\\", 1)[-1] if ok else ""
        finally:
            self.k.CloseHandle(h)

    def wows(self):
        """WoW's windows, topmost first."""
        found = []

        def one(hwnd, _):
            if self.u.IsWindowVisible(hwnd) and core.is_wow_exe(self.exe(hwnd)):
                found.append(hwnd)
            return True
        self.u.EnumWindows(self.each(one), 0)
        return found

    def bring(self, hwnd):
        """That window to the front. True = it is."""
        if self.u.IsIconic(hwnd):
            self.u.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        # (Windows only lets the program with the latest input do this: a mouse move of nothing counts
        # as ours, and unlike the usual tap of Alt it can't open a menu anywhere)
        self.u.mouse_event(1, 0, 0, 0, 0)
        self.u.SetForegroundWindow(hwnd)
        if self.settled(hwnd):
            return True
        mine, other = self.k.GetCurrentThreadId(), self.u.GetWindowThreadProcessId(self.front(), None)
        joined = other and other != mine and self.u.AttachThreadInput(mine, other, True)
        try:
            self.u.BringWindowToTop(hwnd)
            self.u.SetForegroundWindow(hwnd)
        finally:
            if joined:
                self.u.AttachThreadInput(mine, other, False)
        return self.settled(hwnd)

    def settled(self, hwnd):
        for _ in range(10):
            if self.front() == hwnd:
                return True
            time.sleep(0.02)
        return False


class Return:
    """Fed by the controller thread; the switch itself runs on a thread of its own."""

    def __init__(self, config, say=lambda text: None, windows=None, now=time.monotonic):
        self.config, self.say, self.now = config, say, now
        self.windows = windows
        self.push = Push()
        self.wow = None    # the WoW window played last
        self.next = 0      # not again before this moment
        self.thread = None

    def mode(self):
        return self.config().get("pad_to_wow", "off")

    def axis(self, pad, name, value):
        if name in STICKS and self.push.moved(pad, name, value):
            self.wanted()

    def wanted(self):
        """The controller was used: back to WoW, if that's asked for from here. True = switching."""
        mode = self.mode()
        if mode == "off" or self.now() < self.next or self.thread is not None and self.thread.is_alive():
            return False
        if self.windows is None:
            if sys.platform != "win32":
                return False
            self.windows = Windows()
        front = self.windows.front()
        if not front or front == self.wow:
            return False
        exe = self.windows.exe(front)
        if core.is_wow_exe(exe):
            self.wow = front
            return False
        if not leaves(mode, exe):
            return False
        self.next = self.now() + 1
        self.thread = threading.Thread(target=self.switch, args=(exe,), daemon=True)
        self.thread.start()
        return True

    def switch(self, exe):
        try:
            hwnd = pick(self.windows.wows(), self.wow)
            if hwnd is None:
                return
            self.wow = hwnd
            ok = self.windows.bring(hwnd)
            core.note("controller brings WoW back: from %s, %s" % (exe, "done" if ok else "Windows refused"))
            if not ok:
                self.say("(Windows didn't let me bring WoW to the front)")
        except Exception as err:
            core.note("controller brings WoW back: %s" % err)
