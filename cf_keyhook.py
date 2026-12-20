"""(12-16) Keeps keyboard talk keys out of the game.

A held talk key such as Numpad 5 would type 55555 into the chat box the app
just opened. A low-level keyboard hook (Windows) sees the key first: when it
is a talk key, the hook notes it as held and swallows it, so WoW never gets
it. GetAsyncKeyState can't see a swallowed key, so the app asks held() here.

If the hook can't start, or Windows drops it, nothing is swallowed and the
app falls back to GetAsyncKeyState (the key then also reaches the game).
"""
import sys
import threading

WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
LLKHF_INJECTED = 0x10
OUR_KEYS = 0x43465643  # (cf_backbuttons_core.OUR_KEYS: the app's own key presses)


class KeyHook(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.watch = frozenset()  # keys to swallow (set by the app)
        self.watch_any = frozenset()  # (3.11) keys to swallow even when another program sent them
        self.down = set()
        self.learning = False  # (3.12.2: a talk key is being added: every key going down is noted)
        self.tapped = set()
        self.lock = threading.Lock()
        self.ok = False

    def set_watch_any(self, keys):
        self.watch_any = frozenset(keys)
        with self.lock:
            self.down &= set(self.watch) | set(self.watch_any)

    def set_watch(self, keys):
        self.watch = frozenset(keys)
        with self.lock:
            self.down &= set(self.watch) | set(self.watch_any)

    def learn(self, on):
        """Note keys going down until learn(False). A very short tap (Armoury Crate, a macro) is over
        before GetAsyncKeyState looks."""
        with self.lock:
            self.learning = bool(on)
            self.tapped = set()

    def take_tapped(self):
        with self.lock:
            got, self.tapped = self.tapped, set()
        return got

    def held(self):
        with self.lock:
            return set(self.down)

    def run(self):
        if sys.platform != "win32":
            return
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        LRESULT = ctypes.c_ssize_t

        class KBD(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        PROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT
        user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        box = {}

        def proc(code, wparam, lparam):
            try:
                if code == 0:
                    k = ctypes.cast(lparam, ctypes.POINTER(KBD)).contents
                    vk = k.vkCode
                    # (3.11: keys in watch_any are held back even when another program sent them -
                    # iCUE sends a Scuf paddle's key that way - but never the app's own, which carry its mark)
                    mine = k.dwExtraInfo == OUR_KEYS
                    if self.learning and not mine and wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        with self.lock:
                            self.tapped.add(vk)
                    if (vk in self.watch and not (k.flags & LLKHF_INJECTED)) or (vk in self.watch_any and not mine):
                        with self.lock:
                            if wparam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                                self.down.add(vk)
                            elif wparam in (WM_KEYUP, WM_SYSKEYUP):
                                self.down.discard(vk)
                        return 1
            except Exception:
                pass
            return user32.CallNextHookEx(box.get("h"), code, wparam, lparam)

        cb = PROC(proc)
        box["cb"] = cb  # (kept alive)
        box["h"] = user32.SetWindowsHookExW(WH_KEYBOARD_LL, cb, kernel32.GetModuleHandleW(None), 0)
        if not box["h"]:
            return
        self.ok = True
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
