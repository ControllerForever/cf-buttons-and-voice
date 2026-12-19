"""The words on screen: a small always-on-top strip that shows what was heard.

It sits at the top, middle or bottom of the main screen, or where the player
dragged it ("Move it"). Only a windowed / borderless game shows it: one in
exclusive full screen covers it."""
import sys
import time
import tkinter as tk

SPOTS = {"top": "Top", "middle": "Middle", "bottom": "Bottom", "custom": "My spot"}
HEIGHT = {"top": 0.08, "middle": 0.45, "bottom": 0.78}  # (the strip's middle, down the screen)
BG, INK, GOLD = "#101418", "#f3e6b8", "#e8b84a"


def place(spot, size, xy, area):
    """Top-left corner for a strip of this size. xy = its middle (My spot); area = (left, top, right, bottom)
    of the screen it's on. Always all on that screen, however long the line is."""
    w, h = size
    left, top, right, bottom = area
    if spot == "custom" and xy:
        cx, cy = xy
    else:
        cx = (left + right) / 2
        cy = top + (bottom - top) * HEIGHT.get(spot, HEIGHT["bottom"])
    return (int(max(left, min(cx - w / 2, right - w))), int(max(top, min(cy - h / 2, bottom - h))))


def screen_at(xy, fallback):
    """The screen this point is on (the nearest one when that monitor is gone)."""
    if sys.platform != "win32":
        return fallback
    try:
        import ctypes
        from ctypes import wintypes

        class INFO(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

        user32 = ctypes.WinDLL("user32")  # (an own copy: argtypes set here change nothing elsewhere)
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(INFO)]
        info = INFO(size=ctypes.sizeof(INFO))
        if user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(int(xy[0]), int(xy[1])), 2), ctypes.byref(info)):
            m = info.monitor
            return (m.left, m.top, m.right, m.bottom)
    except Exception:
        pass
    return fallback


class Strip:
    """config: talk_overlay, talk_spot, talk_spot_xy. on_moved() once the player is done dragging."""

    def __init__(self, root, config, on_moved):
        self.root, self.config, self.on_moved = root, config, on_moved
        self.win = self.grab = None
        self.hide_at = 0
        self.moving = False

    def _make(self):
        w = self.win = tk.Toplevel(self.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.attributes("-alpha", 0.88)
        self.edge = tk.Frame(w, bg=BG, padx=2, pady=2)
        self.edge.pack()
        box = tk.Frame(self.edge, bg=BG)
        box.pack()
        self.label = tk.Label(box, text="", font=("Segoe UI", 15), fg=INK, bg=BG, padx=16, pady=6, wraplength=900)
        self.label.pack(side="left")
        self.done = tk.Label(box, text="Done", font=("Segoe UI Semibold", 11), fg=BG, bg=GOLD, padx=12, pady=4, cursor="hand2")
        self.done.bind("<ButtonRelease-1>", lambda e: self.stop_move())
        for part in (self.edge, box, self.label):
            part.bind("<ButtonPress-1>", self._press)
            part.bind("<B1-Motion>", self._drag)

    def _area(self):
        main = (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        xy = self.config.get("talk_spot_xy")
        return screen_at(xy, main) if self.config.get("talk_spot") == "custom" and xy else main

    def _put(self):
        self.win.update_idletasks()
        size = (self.win.winfo_reqwidth(), self.win.winfo_reqheight())
        x, y = place(self.config.get("talk_spot"), size, self.config.get("talk_spot_xy"), self._area())
        self.win.geometry("+%d+%d" % (x, y))
        self.win.deiconify()
        self.win.attributes("-topmost", True)

    def show(self, text, seconds):
        if self.moving or not self.config.get("talk_overlay", True):
            return
        try:
            if self.win is None:
                self._make()
            self.label.configure(text=text)
            self._put()
            self.hide_at = time.time() + seconds
        except tk.TclError:
            pass

    def hide(self):
        if self.moving:
            return
        try:
            if self.win is not None:
                self.win.withdraw()
        except tk.TclError:
            pass
        self.hide_at = 0

    def tick(self):
        if self.hide_at and time.time() > self.hide_at:
            self.hide()

    # ---- Move it
    def start_move(self):
        if self.win is None:
            self._make()
        self.moving, self.hide_at = True, 0
        self.label.configure(text="Drag me where you want your words", cursor="fleur")
        self.edge.configure(bg=GOLD)
        self.done.pack(side="right", padx=(0, 10))
        self._put()

    def stop_move(self):
        if not self.moving:
            return
        self.moving = False
        self.grab = None
        self.label.configure(cursor="")
        self.edge.configure(bg=BG)
        self.done.pack_forget()
        self.hide()
        self.on_moved()

    def _press(self, e):
        if self.moving:
            self.grab = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def _drag(self, e):
        if not (self.moving and self.grab):
            return
        w, h = self.win.winfo_width(), self.win.winfo_height()
        x, y = e.x_root - self.grab[0], e.y_root - self.grab[1]
        self.config["talk_spot"], self.config["talk_spot_xy"] = "custom", [x + w // 2, y + h // 2]
        self.win.geometry("+%d+%d" % (x, y))
