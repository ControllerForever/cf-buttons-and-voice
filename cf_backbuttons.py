"""CF Buttons and Voice (was CF Back Buttons): turns controller back buttons into keys WoW doesn't use
(F13 - F24), so Controller Forever's back button setup can take them.

Run it, press Add Back Button, press the back button, pick a key. Keep it
open while you play (minimised is fine). In WoW: Controller Forever >
Back Buttons > set up L4 / R4..., press the back button: it comes in as
the key.

  python cf_backbuttons.py          the window
  python cf_backbuttons.py --list   lists controllers and their buttons, sends nothing
  python cf_backbuttons.py --rawscan 15 out.txt   raw HID scan: press back buttons, see which bits change
"""
import os
import queue
import sys
import threading
import time

# read the controller while WoW has focus, not only this window
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"
os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"

import cf_backbuttons_core as core

APP_NAME = "CF Buttons and Voice"
VERSION = core.VERSION  # (shared with the Steam Deck plugin)


class Pads(threading.Thread):
    """Reads every controller (SDL, through pygame) on its own thread.
    Messages to the window go in self.out."""

    def __init__(self, config, send):
        super().__init__(daemon=True)
        import cf_binds
        self.mapper = cf_binds.Binds(config, send)  # (3.11: tap / long / double / chords / toggle)
        self.send = send
        self.voice = None  # set by the window (cf_voice.Voice)
        self.pending_send = None  # a line waiting its grace period before Enter
        self.talking = None  # (guid, button, entry) of the talk button held
        self.cancel_until = 0
        self.keys_held = set()  # (keyboard keys held, for keyboard talk buttons)
        self.hook = None  # (cf_keyhook.KeyHook: keeps typing talk keys out of the game)
        self.learn_armed = False
        self.out = queue.Queue()
        self.devices = {}  # instance id -> {"guid", "name", "by_index", "joy"}
        self.learning = False
        self.stopping = False
        self.lock = threading.Lock()
        self.mirror = None         # (3.11: cf_mirror.Mirror while the virtual controller is on)
        self.virtual_ids = set()   # (its own joystick ids: never read back)
        self.gyro_held = False     # (3.11: the gyro button held / toggled on)
        self.gyro_toggled = False

    def run(self):
        import pygame
        try:
            pygame.display.init()  # (the event queue needs it; no window is made)
            pygame.joystick.init()
            try:
                from pygame._sdl2 import controller as sdl_controller
                sdl_controller.init()
            except Exception:
                sdl_controller = None
        except Exception as err:
            self.out.put(("error", "Couldn't read controllers: %s" % err))
            return
        while not self.stopping:
            with self.lock:
                busy = self.mapper.busy()
            # (3.11: keys acting as modifiers on the virtual pad are looked at every 5 ms)
            fast = self.mirror is not None and self.mirror.on()
            event = pygame.event.wait(5 if fast else 8 if busy else 50)
            with self.lock:
                for key in self.mapper.tick(time.monotonic()):
                    self.out.put(("press", "", "", key))
            # (10-20: F keys - a paddle iCUE sends as a key - as talk buttons,
            # read at most 20 times a second)
            try:
                self.poll_keys()
            except Exception as err:
                self.out.put(("error", "keys: %s" % err))
            if event.type == pygame.NOEVENT:
                continue
            try:
                self.handle(pygame, sdl_controller, event)
            except Exception as err:  # one bad event never stops the app
                self.out.put(("error", str(err)))
        with self.lock:
            self.mapper.release_all()
        pygame.quit()

    def poll_keys(self):
        """Keyboard keys (and mouse side buttons) held now (Windows, read
        only): learning a talk button, or keyboard talk buttons going down /
        up. (12-16: any key, not just F1 - F24; keys that type are kept out of
        the game by cf_keyhook while they're talk buttons.)"""
        if sys.platform != "win32":
            return
        import ctypes
        learning = self.learning in ("talk", "button", "wizard")
        if self.hook is None:
            import cf_keyhook
            self.hook = cf_keyhook.KeyHook()
            self.hook.start()
        config = self.mapper.config
        talk_keys = core.keyboard_talk_keys(config)
        # (3.11, owner: iCUE sends a Scuf paddle as a KEY - "a KEYBOARD press first then the
        # CONTROLLER modifier of choice") keys acting as LT / RT / LT + LB... on the virtual pad
        acts = {b["button"]: b for b in config.get("buttons", [])
                if b.get("guid") == core.KEYBOARD and b.get("acts") and isinstance(b.get("button"), int)}
        mirror_on = self.mirror is not None and self.mirror.on()
        swallow = set() if learning else set(vk for vk in talk_keys if core.key_is_swallowed(vk))
        if swallow != set(self.hook.watch):
            self.hook.set_watch(swallow)
        swallow_any = set() if learning or not mirror_on else set(acts)
        if swallow_any != set(self.hook.watch_any):
            self.hook.set_watch_any(swallow_any)
        watch = list(core.TALK_KEYS) if learning else list(talk_keys) + list(acts)
        if not watch and not self.keys_held:
            return
        user32 = ctypes.windll.user32
        now = set(vk for vk in watch if user32.GetAsyncKeyState(vk) & 0x8000) | self.hook.held()
        if learning and not self.learn_armed:
            # (keys already down when learning started - the Enter or Space
            # that pressed the Add button - don't count)
            self.learn_armed = True
            self.keys_held = now
            return
        if not learning:
            self.learn_armed = False
        downs, ups = core.key_changes(self.keys_held, now)
        self.keys_held = now
        for vk in downs:
            if learning and self.learning in ("button", "wizard") and not core.key_is_paddle_key(vk):
                continue  # (a letter typed meanwhile is never a paddle)
            if learning:
                target = self.learning
                self.learning = False
                self.learn_armed = False
                name = core.key_name(vk)
                core.note("learned the %s key %s" % ("talk" if target == "talk" else "back button", name))
                self.out.put(("learned", core.KEYBOARD, "Mouse" if vk in core.MOUSE_KEYS else "Keyboard", vk,
                              "key" if core.key_is_spare(vk) or not core.key_is_swallowed(vk) else "typing",
                              name, target, "none"))
                return
            if vk in acts:
                if mirror_on:
                    self.mirror.hold((core.KEYBOARD, vk), acts[vk]["acts"], True)
                self.out.put(("held", core.KEYBOARD, "Keyboard", vk, True))
                continue
            talk = core.is_talk(config, core.KEYBOARD, vk) if self.voice is not None else None
            if talk:
                self.talking = (core.KEYBOARD, vk, talk)
                self.talk(config, True, talk.get("channel", "default"))
        for vk in ups:
            if vk in acts:
                if self.mirror is not None:
                    self.mirror.hold((core.KEYBOARD, vk), acts[vk]["acts"], False)
                self.out.put(("held", core.KEYBOARD, "Keyboard", vk, False))
                continue
            if self.talking and self.talking[0] == core.KEYBOARD and self.talking[1] == vk:
                talk = self.talking[2]
                self.talking = None
                self.talk(config, False, talk.get("channel", "default"))

    def handle(self, pygame, sdl_controller, event):
        if event.type == pygame.JOYDEVICEADDED:
            joy = pygame.joystick.Joystick(event.device_index)
            by_index, axes = {}, {}
            if sdl_controller is not None:
                try:
                    if sdl_controller.is_controller(event.device_index):
                        mapping = sdl_controller.Controller(event.device_index).get_mapping()
                        by_index = core.parse_mapping(mapping)
                        axes = core.parse_axes(mapping)
                except Exception:
                    by_index, axes = {}, {}
            m = self.mirror
            if m is not None and m.on() and time.time() - m.started_at < 4 and "xbox 360" in joy.get_name().lower() \
                    and not self.virtual_ids:
                self.virtual_ids.add(joy.get_instance_id())  # (our own virtual pad showing up)
                return
            self.devices[joy.get_instance_id()] = {"guid": joy.get_guid(), "name": joy.get_name(),
                                                   "by_index": by_index, "joy": joy, "axes": axes,
                                                   "buttons": joy.get_numbuttons(), "lt": False, "rt": False}
            self.out.put(("devices", self.device_list()))
        elif event.type == pygame.JOYDEVICEREMOVED:
            dev = self.devices.pop(event.instance_id, None)
            if dev:
                with self.lock:
                    # (another one of the same kind may still be in)
                    if not any(d["guid"] == dev["guid"] for d in self.devices.values()):
                        self.mapper.release_device(dev["guid"])
            self.out.put(("devices", self.device_list()))
        elif event.type == pygame.JOYAXISMOTION:
            dev = self.devices.get(event.instance_id)
            if not dev:
                return
            axes = dev.get("axes", {})
            if self.mirror is not None and self.mirror.on():
                for name, idx in axes.items():
                    if idx == event.axis:
                        self.mirror.axis(name, event.value)
            # (a trigger's axis sits at -1 released, +1 pressed)
            for name, flag in (("lefttrigger", "lt"), ("righttrigger", "rt")):
                if event.axis == axes.get(name):
                    dev[flag] = event.value > 0
        elif event.type == pygame.JOYHATMOTION:
            dev = self.devices.get(event.instance_id)
            if not dev or event.hat != 0:
                return
            new = core.hat_code(*event.value)
            if self.mirror is not None and self.mirror.on():
                self.mirror.hat(new)
            old = dev.get("hat", 0)
            if old and old != new:
                self.press(dev, core.hat_button(old), False)
            if new and new != old:
                self.press(dev, core.hat_button(new), True)
            dev["hat"] = new
        elif event.type in (pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP):
            dev = self.devices.get(event.instance_id)
            if not dev:
                return
            if self.mirror is not None and self.mirror.on():
                name = dev["by_index"].get(event.button)
                if name:
                    self.mirror.button(name, event.type == pygame.JOYBUTTONDOWN)
            self.press(dev, event.button, event.type == pygame.JOYBUTTONDOWN)

    def press(self, dev, button, down):
        """One button (or D-pad direction) going down or up."""
        if True:
            mods = core.mods_code(dev.get("lt"), dev.get("rt"))
            if down and self.learning:
                target, self.learning = self.learning, False
                kind, label = core.classify(button, dev["by_index"])
                self.out.put(("learned", dev["guid"], dev["name"], button, kind, label, target, mods))
                return
            config = self.mapper.config
            gb = config.get("gyro_button")
            if gb and gb.get("button") == button and (gb.get("guid") == dev["guid"] or gb.get("device") == dev["name"]):
                self.gyro_held = down
                if down:
                    self.gyro_toggled = not self.gyro_toggled
            # (a talk button held: its release ends the talk whatever the triggers do meanwhile)
            talk = None
            if self.voice is not None:
                if down:
                    talk = core.is_talk(config, dev["guid"], button, mods)
                    if talk:
                        self.talking = (dev["guid"], button, talk)
                elif self.talking and self.talking[0] == dev["guid"] and self.talking[1] == button:
                    talk = self.talking[2]
                    self.talking = None
            if talk:
                self.talk(config, down, talk.get("channel", "default"))
                return
            # (3.11) a back button acting as LT / RT / LT + LB ... on the virtual controller
            if self.mirror is not None and self.mirror.on():
                import cf_binds
                e = cf_binds.match_entry(config.get("buttons", []), dev["guid"], dev["name"], button)
                if e and e.get("acts"):
                    self.mirror.hold((dev["guid"], button), e["acts"], down)
                    self.out.put(("held", dev["guid"], dev["name"], button, down))
                    return
            with self.lock:
                key = self.mapper.button(dev["guid"], button, down, time.monotonic(), dev["name"])
            self.out.put(("held", dev["guid"], dev["name"], button, down))
            if down:
                kind, label = core.classify(button, dev["by_index"])
                self.out.put(("press", dev["name"], label, key))

    def talk(self, config, down, channel="default"):
        """Hold: chat opens (Enter) and the mic listens. Let go: the words
        go in (with the button's channel, or the one said first), and are
        sent if chosen; nothing heard, or "cancel", closes chat."""
        import cf_voice
        open_chat = config.get("talk_open_chat", True)
        if down:
            # (a tap while a line waits to be sent: the line is thrown away)
            pending = self.pending_send
            if pending is not None:
                self.pending_send = None
                try:
                    pending.cancel()
                except Exception:
                    pass
                self.send("ESCAPE", None)
                self.out.put(("overlay", "(cancelled)"))
                self.cancel_until = time.time() + 1.0
                return
            if config.get("talk_wow_only") and not wow_in_front():
                # (3.10, mottigejean: it typed into Discord) only WoW gets the words
                core.note("talk button down: WoW isn't in front (%s) - nothing done" % front_title())
                self.out.put(("overlay", "(WoW isn't in front - nothing typed)"))
                self.blocked_press = True
                return
            self.blocked_press = False
            started = self.voice.start(config.get("talk_mic"))
            core.note("talk button down (channel %s): microphone %s, open chat %s"
                      % (channel, "on" if started else "DID NOT START", open_chat))
            if started:
                if open_chat:
                    self.send("ENTER", None)
                if config.get("talk_sounds", True):
                    cf_voice.beep("start")
                self.out.put(("talk", "Listening... (%s)" % core.CHANNEL_LABEL.get(channel, channel)))
            return

        if time.time() < getattr(self, "cancel_until", 0):
            return  # (the release of the cancelling tap)
        if getattr(self, "blocked_press", False):
            self.blocked_press = False
            return

        def type_text(text):
            import cf_text
            how, digits, swaps, out_lang = core.write_settings(config)
            line = core.route_text(text, channel, out_lang) if text else None
            line = cf_text.write_line(line, how, digits, swaps, out_lang) if line else None
            if line and config.get("talk_wow_only") and not wow_in_front():
                core.note("heard %r but WoW isn't in front any more (%s): not typed" % (text, front_title()))
                self.out.put(("overlay", "(WoW isn't in front - not typed)"))
                return
            core.note("heard %r -> typing %r (send it: %s)" % (text, line, config.get("talk_send", False)))
            if line:
                grace = config.get("talk_grace", 2) if config.get("talk_send", False) else 0
                if grace and grace > 0:
                    # the words go in now; Enter after the grace, unless a tap cancels
                    self.send("TYPE", (line, False, False))
                    self.out.put(("overlay", "%s   (sending in %g s - tap to cancel)" % (line, grace)))

                    def go():
                        self.pending_send = None
                        self.send("ENTER", None)
                        if config.get("talk_close", False):
                            time.sleep(0.12)
                            self.send("ESCAPE", None)
                        if config.get("talk_sounds", True):
                            cf_voice.beep("done")
                        self.out.put(("overlay", line))

                    timer = threading.Timer(grace, go)
                    timer.daemon = True
                    self.pending_send = timer
                    timer.start()
                    return
                self.send("TYPE", (line, config.get("talk_send", False), config.get("talk_close", False)))
                if config.get("talk_sounds", True):
                    cf_voice.beep("done")
                self.out.put(("overlay", line))
            else:
                if open_chat:
                    self.send("ESCAPE", None)
                self.out.put(("overlay", "(nothing)" if not text else "(cancelled)"))

        self.voice.stop(type_text)

    def device_list(self):
        return [(d["name"], d["guid"], d["buttons"]) for d in self.devices.values()]

    def set_config(self, config):
        with self.lock:
            self.mapper.release_all()
            self.mapper.config = config


# (raketjan in #cf-voice: a "trollerizer") the fun set Word swaps can add
TROLL_SWAPS = ["the = da", "them = dem", "they = dey", "this = dis", "that = dat", "you = ya", "your = ur",
               "are = r", "going to = gonna", "want to = wanna", "my = me", "yes = yarr", "hello = oi"]


def _front_process():
    """(exe name, window title) of the window in front (Windows only)."""
    try:
        import ctypes
        from ctypes import wintypes
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = user32.GetForegroundWindow()
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), title, 256)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        kernel32.OpenProcess.restype = ctypes.c_void_p
        h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        exe = ""
        if h:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
                exe = os.path.basename(buf.value)
            kernel32.CloseHandle(ctypes.c_void_p(h))
        return exe, title.value
    except Exception:
        return "", ""


def wow_in_front():
    """WoW (Wow.exe, WowClassic.exe ...) is the window in front."""
    exe, title = _front_process()
    return core.is_wow_window(exe, title)


def front_title():
    exe, title = _front_process()
    return "%s - %s" % (exe or "?", title or "?")


def list_controllers():
    """--list: what SDL sees, and nothing sent."""
    import pygame
    pygame.display.init()
    pygame.joystick.init()
    try:
        from pygame._sdl2 import controller as sdl_controller
        sdl_controller.init()
    except Exception:
        sdl_controller = None
    pygame.event.pump()
    count = pygame.joystick.get_count()
    print("%d controller(s)" % count)
    for i in range(count):
        joy = pygame.joystick.Joystick(i)
        by = {}
        if sdl_controller is not None and sdl_controller.is_controller(i):
            by = core.parse_mapping(sdl_controller.Controller(i).get_mapping())
        extra = [b for b in range(joy.get_numbuttons()) if core.classify(b, by)[0] == "extra"]
        print("- %s  guid=%s  buttons=%d  own buttons (back button candidates): %s"
              % (joy.get_name(), joy.get_guid(), joy.get_numbuttons(),
                 ", ".join(core.classify(b, by)[1] for b in extra) or "none"))
    pygame.quit()


def apply_theme(root, ttk):
    """12-15: Controller Forever's look - dark panels, gold headings, blue accents."""
    C = {"bg": "#0f1218", "pan": "#171c25", "pan2": "#1f2633", "line": "#2a3343", "ink": "#e9edf3",
         "mut": "#9aa6b8", "dim": "#6f7b8e", "gold": "#d9b25a", "blue": "#4aa8ff", "blue2": "#6cbaff",
         "grn": "#5fd38d", "grn2": "#7be0a3", "red": "#ff6b5b", "red2": "#ff8a7d"}
    root.configure(bg=C["bg"])
    for opt, val in (("*Background", C["bg"]), ("*Foreground", C["ink"]), ("*Font", ("Segoe UI", 10)),
                     ("*TCombobox*Listbox.background", C["pan2"]), ("*TCombobox*Listbox.foreground", C["ink"]),
                     ("*TCombobox*Listbox.selectBackground", C["blue"]),
                     ("*TCombobox*Listbox.selectForeground", "#06121f")):
        root.option_add(opt, val)
    try:  # dark Windows title bar (Windows 10 20H1+ / 11)
        import ctypes
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(on), ctypes.sizeof(on))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ctypes.c_int(0x00181210)), 4)
    except Exception:
        pass
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=C["bg"], foreground=C["ink"], fieldbackground=C["pan2"], bordercolor=C["line"],
                 lightcolor=C["pan"], darkcolor=C["pan"], troughcolor=C["pan2"], focuscolor=C["blue"],
                 font=("Segoe UI", 10))
    st.configure("TButton", background=C["pan2"], foreground=C["ink"], padding=(12, 5), relief="flat")
    st.map("TButton", background=[("active", C["line"]), ("pressed", C["line"])])
    st.configure("Ghost.TButton", background=C["pan2"], foreground=C["ink"], padding=(10, 4), bordercolor=C["pan2"],
                 lightcolor=C["pan2"], darkcolor=C["pan2"])
    st.map("Ghost.TButton", background=[("active", C["line"])], lightcolor=[("active", C["line"])], darkcolor=[("active", C["line"])])
    st.configure("Accent.TButton", background=C["blue"], foreground="#06121f", font=("Segoe UI Semibold", 10))
    st.map("Accent.TButton", background=[("active", C["blue2"]), ("pressed", C["blue2"])])
    st.configure("TCheckbutton", background=C["bg"], foreground=C["ink"], indicatorbackground=C["pan2"],
                 indicatorforeground=C["blue"], padding=(0, 3))
    st.map("TCheckbutton", background=[("active", C["bg"])], indicatorbackground=[("selected", C["blue"])],
           indicatorforeground=[("selected", "#06121f")])
    st.configure("TCombobox", fieldbackground=C["pan2"], background=C["pan2"], foreground=C["ink"],
                 arrowcolor=C["mut"], padding=(8, 4), selectbackground=C["pan2"], selectforeground=C["ink"],
                 bordercolor=C["pan2"], lightcolor=C["pan2"], darkcolor=C["pan2"], arrowsize=13)
    st.map("TCombobox", fieldbackground=[("readonly", C["pan2"])], foreground=[("readonly", C["ink"])],
           background=[("active", C["line"]), ("readonly", C["pan2"])], arrowcolor=[("active", C["ink"])],
           bordercolor=[("focus", C["blue"])], lightcolor=[("focus", C["pan2"])], darkcolor=[("focus", C["pan2"])],
           selectbackground=[("readonly", C["pan2"])], selectforeground=[("readonly", C["ink"])])
    st.configure("Treeview", background=C["pan"], fieldbackground=C["pan"], foreground=C["ink"], rowheight=24,
                 borderwidth=0)
    st.map("Treeview", background=[("selected", C["blue"])], foreground=[("selected", "#06121f")])
    st.configure("Treeview.Heading", background=C["pan2"], foreground=C["mut"], relief="flat",
                 font=("Segoe UI Semibold", 9), padding=(6, 5))
    st.map("Treeview.Heading", background=[("active", C["pan2"])])
    return C


def card(root, C, title, sub):
    """A CF panel: gold title, grey line under it; returns the frame to fill."""
    outer = tk_frame(root, C["line"])
    outer.pack(fill="x", padx=16, pady=6)
    inner = tk_frame(outer, C["pan"])
    inner.pack(fill="both", expand=True, padx=1, pady=1)
    import tkinter as tk
    tk.Label(inner, text=title, fg=C["gold"], bg=C["pan"], font=("Segoe UI Semibold", 11)).pack(anchor="w", padx=10, pady=(10, 0))
    tk.Label(inner, text=sub, fg=C["mut"], bg=C["pan"]).pack(anchor="w", padx=10, pady=(0, 4))
    return inner


def tk_frame(parent, bg):
    import tkinter as tk
    return tk.Frame(parent, bg=bg)


def main_window():
    import tkinter as tk
    from tkinter import messagebox, ttk

    # (10-20: the talk log starts with what we are and how we run)
    try:
        import ctypes
        admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        admin = "?"
    core.note("---- %s %s started (as administrator: %s)" % (APP_NAME, VERSION, admin))
    config = core.load_config()
    send = core.windows_sender() if sys.platform == "win32" else (lambda key, down: None)
    pads = Pads(config, send)
    pads.start()

    root = tk.Tk()
    root.title("%s %s" % (APP_NAME, VERSION))
    root.minsize(560, 420)
    pad = {"padx": 10, "pady": 4}
    C = apply_theme(root, ttk)
    import cf_ui
    art = cf_ui.Art(root, C)
    cf_ui.style_buttons(ttk.Style(root), art, C)
    globals_box = {}
    # (12-16, Italian in #cf-voice: "no scroll bar in that app") the page
    # scrolls: a canvas holds it, the bar shows only when it doesn't fit.
    st_ = ttk.Style(root)
    st_.configure("CF.Vertical.TScrollbar", background=C["line"], troughcolor=C["bg"], bordercolor=C["bg"],
                  lightcolor=C["line"], darkcolor=C["line"], arrowcolor=C["mut"], gripcount=0, arrowsize=12)
    st_.map("CF.Vertical.TScrollbar", background=[("active", C["dim"])])
    scroll_canvas = tk.Canvas(root, bg=C["bg"], highlightthickness=0, bd=0)
    scroll_bar = ttk.Scrollbar(root, orient="vertical", command=scroll_canvas.yview, style="CF.Vertical.TScrollbar")
    scroll_canvas.configure(yscrollcommand=scroll_bar.set)
    scroll_canvas.pack(side="left", fill="both", expand=True)
    page = tk.Frame(scroll_canvas, bg=C["bg"])
    page_item = scroll_canvas.create_window(0, 0, window=page, anchor="nw")
    scroll_box = {"fit": None}

    def page_fits(_=None):
        scroll_canvas.configure(scrollregion=(0, 0, page.winfo_reqwidth(), page.winfo_reqheight()))
        fits = page.winfo_reqheight() <= scroll_canvas.winfo_height() + 1
        if fits != scroll_box["fit"]:
            scroll_box["fit"] = fits
            if fits:
                scroll_bar.pack_forget()
                scroll_canvas.yview_moveto(0)
            else:
                scroll_bar.pack(side="right", fill="y", before=scroll_canvas)

    def canvas_sized(e):
        scroll_canvas.itemconfigure(page_item, width=e.width)
        page_fits()

    page.bind("<Configure>", page_fits)
    scroll_canvas.bind("<Configure>", canvas_sized)

    def wheel(e):
        w = root.winfo_containing(e.x_root, e.y_root)
        while w is not None and w is not scroll_canvas:
            if isinstance(w, ttk.Treeview) or w is root:
                return
            w = w.master
        if w is scroll_canvas and not scroll_box["fit"]:
            scroll_canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    root.bind_all("<MouseWheel>", wheel, add="+")
    status_var = tk.StringVar(value="")
    on_var = tk.StringVar()
    learn_box = {"win": None, "deadline": 0}
    devices_var = tk.StringVar(value="Looking for controllers...")
    press_var = tk.StringVar(value="Last press: -")
    engine_var = tk.StringVar(value="Speech engine: not loaded")
    heard_var = tk.StringVar(value="")

    def label(parent, text=None, var=None, fg=None, font=None, **kw):
        return tk.Label(parent, text=text, textvariable=var, fg=fg or C["ink"], bg=parent["bg"],
                        font=font or ("Segoe UI", 10), justify="left", **kw)

    def section(parent, title):
        """A small gold heading with a thin line - groups settings without boxes."""
        f = tk.Frame(parent, bg=parent["bg"])
        f.pack(fill="x", padx=18, pady=(12, 2))
        label(f, title.upper(), fg=C["gold"], font=("Segoe UI Semibold", 9)).pack(side="left")
        tk.Frame(f, bg=C["line"], height=1).pack(side="left", fill="x", expand=True, padx=(8, 0), pady=(2, 0))
        return f

    def body(parent):
        f = tk.Frame(parent, bg=parent["bg"])
        f.pack(fill="x", padx=18, pady=2)
        return f

    # ---- header: title + engine state
    head = tk.Frame(page, bg=C["bg"])
    head.pack(fill="x", padx=18, pady=(14, 4))
    label(head, "CONTROLLER FOREVER", fg=C["gold"], font=("Segoe UI Semibold", 8)).pack(anchor="w")
    label(head, "Voice Chat", font=("Georgia", 19, "bold")).pack(anchor="w")
    label(head, "Hold a talk button, speak, let go - your words go into WoW chat.", fg=C["mut"]).pack(anchor="w")

    # ---- update bar (3.11, owner 12-17): shows only when GitHub has a newer version
    import cf_update
    upd = {"info": None, "busy": False, "msg": None, "shown": False}
    upd_bar = tk.Frame(page, bg=C["pan"], highlightthickness=1, highlightbackground=C["gold"])
    upd_var = tk.StringVar(value="")
    label(upd_bar, var=upd_var, fg=C["ink"], font=("Segoe UI Semibold", 10)).pack(side="left", padx=(10, 6), pady=6)
    upd_btn = ttk.Button(upd_bar, style="Accent.TButton", text="Update", command=lambda: start_update())
    upd_btn.pack(side="right", padx=8, pady=4)

    def show_update():
        info = upd["info"]
        if not info or upd["busy"]:
            return
        upd_var.set("Version %s is out (you have %s)." % (info["latest"], VERSION))
        upd_btn.configure(text="Update to %s" % info["latest"] if cf_update.can_self_update() else "Open download page",
                          state="normal")
        if not upd["shown"]:
            upd_bar.pack(fill="x", padx=18, pady=(6, 0), after=head)
            upd["shown"] = True

    def check_loop():
        time.sleep(5)
        while True:
            try:
                upd["info"] = cf_update.check()
                if upd["info"]:
                    core.note("update: %s is out" % upd["info"]["latest"])
            except Exception as err:
                core.note("update check failed: %s" % (err,))
            time.sleep(6 * 3600)

    def start_update():
        info = upd["info"]
        if not info or upd["busy"]:
            return
        if not cf_update.can_self_update():
            import webbrowser
            webbrowser.open(info.get("page") or cf_update.PAGE)
            return
        upd["busy"] = True
        upd_btn.configure(state="disabled", text="Downloading...")
        upd_var.set("Downloading %s..." % info["latest"])

        def work():
            exe = cf_update.own_exe()
            try:
                new = cf_update.download(info, exe, progress=lambda f: upd.__setitem__("msg", ("pct", f)))
                upd["msg"] = ("ready", new)
            except Exception as err:
                core.note("update download failed: %s" % (err,))
                upd["msg"] = ("fail", str(err))
        threading.Thread(target=work, daemon=True).start()

    def update_tick():
        msg, upd["msg"] = upd["msg"], None
        if msg and msg[0] == "pct":
            upd_var.set("Downloading %s... %d%%" % (upd["info"]["latest"], int(msg[1] * 100)))
        elif msg and msg[0] == "fail":
            upd["busy"] = False
            upd_var.set("Update didn't download: %s" % msg[1])
            upd_btn.configure(state="normal", text="Try again")
        elif msg and msg[0] == "ready":
            upd_var.set("Restarting into %s..." % upd["info"]["latest"])
            try:
                cf_update.swap(cf_update.own_exe(), msg[1])
                core.note("update: swapped in %s, restarting" % upd["info"]["latest"])
                root.after(200, closing)
            except Exception as err:
                core.note("update swap failed: %s" % (err,))
                upd["busy"] = False
                upd_var.set("Couldn't swap in the new version: %s" % err)
                upd_btn.configure(state="normal", text="Try again")
        elif not upd["busy"]:
            show_update()
            if cf_update.AUTO and upd["info"]:
                start_update()
        root.after(300, update_tick)

    threading.Thread(target=check_loop, daemon=True).start()
    root.after(300, update_tick)

    # ---- last heard: a strip like the one in game
    strip = tk.Frame(page, bg=C["pan"], highlightthickness=1, highlightbackground=C["line"])
    strip.pack(fill="x", padx=18, pady=(8, 0))
    dot = tk.Label(strip, text="\u25cf", fg=C["mut"], bg=C["pan"], font=("Segoe UI", 10))
    dot.pack(side="left", padx=(10, 4), pady=6)
    label(strip, var=engine_var, fg=C["mut"]).pack(side="left", pady=6)
    battery_var = tk.StringVar(value="")  # (3.11: controller battery)
    label(strip, var=battery_var, fg=C["mut"]).pack(side="right", padx=10, pady=6)
    heard_row = tk.Frame(page, bg=C["bg"])
    heard_row.pack(fill="x", padx=18)
    label(heard_row, var=heard_var, fg=C["blue"], font=("Segoe UI Semibold", 10), wraplength=520).pack(anchor="w", pady=(4, 0))
    globals_box["engine_dot"] = dot

    # ---- talk buttons
    import cf_voice
    voice_frame = page
    s = section(page, "Talk buttons")
    b = body(page)
    talks_tree = ttk.Treeview(b, columns=("button", "channel", "device"), show="headings", height=3)
    for col, title, width in (("button", "Button", 120), ("channel", "Speaks to", 140), ("device", "Controller", 220)):
        talks_tree.heading(col, text=title)
        talks_tree.column(col, width=width, anchor="w")
    talks_tree.pack(fill="x")

    def talk_label():
        talks_tree.delete(*talks_tree.get_children())
        for i, t in enumerate(config.get("talks", [])):
            talks_tree.insert("", "end", iid=str(i), values=(t["label"], core.CHANNEL_LABEL.get(t["channel"], t["channel"]), t["device"]))
        talks_tree.configure(height=max(2, min(5, len(config.get("talks", [])))))

    def set_talk_button():
        # (10-20: an F key works too - a paddle iCUE sends as a key - so no
        # controller is needed for that)
        pads.learn_armed = False
        pads.learning = "talk"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press the button to talk with: a controller button or D-pad direction (hold LT or RT "
                       "first for a trigger combination), or any keyboard key or mouse side button - 10 seconds...")

    def remove_talk():
        for iid in talks_tree.selection():
            t = config["talks"][int(iid)]
            core.remove_talk(config, t["guid"], t["button"], t.get("mods", "none"))
        save()

    def pick_channel(guid, device, button, label_, kind, mods="none"):
        win = tk.Toplevel(root)
        win.title("Talk button")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        tk.Label(win, text="%s%s on %s" % (core.MODS_LABEL[mods], label_, device)).grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        tk.Label(win, text="Speaks to:").grid(row=1, column=0, sticky="w", **pad)
        box = ttk.Combobox(win, values=[lab for _, lab, _ in core.CHANNELS], state="readonly", width=14)
        box.set(core.CHANNELS[0][1])
        box.grid(row=1, column=1, sticky="w", **pad)
        tk.Label(win, fg=C["mut"], wraplength=360, justify="left",
                 text="Group (auto): raid / instance / party / say for the group you're in. Whisper target: the player "
                      "you target, else the last one who whispered you (both need Controller Forever 3.9.35+). "
                      "Or say the channel first: \"party ready\", \"group pull in ten\", \"whisper on my way\". "
                      "\"Cancel\" throws the line away.").grid(
            row=2, column=0, columnspan=2, sticky="w", **pad)

        def ok():
            key = "default"
            for k, lab, _ in core.CHANNELS:
                if lab == box.get():
                    key = k
            core.set_talk(config, guid, device, button, label_, key, mods)
            save()
            win.destroy()
            status_var.set("Talk button: %s%s -> %s.%s" % (core.MODS_LABEL[mods], label_, core.CHANNEL_LABEL[key], (
                " It still does its own job in WoW too - a button you don't use is best." if kind == "regular" else
                " While this app is open, %s only talks: the game won't get it." % label_ if kind == "typing" else "")))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=3, column=0, **pad)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=3, column=1, **pad)

    row = tk.Frame(b, bg=C["bg"])
    row.pack(fill="x", pady=(6, 0))
    ttk.Button(row, style="Accent.TButton", text="+ Add Talk Button", command=set_talk_button).pack(side="left")
    ttk.Button(row, style="Ghost.TButton", text="Remove", command=remove_talk).pack(side="left", padx=6)
    status_lab = label(b, var=status_var, fg=C["grn"], wraplength=520)

    def status_shown(*_):
        # (only takes room when it has something to say)
        if status_var.get():
            status_lab.pack(anchor="w", pady=(4, 0))
        else:
            status_lab.pack_forget()

    status_var.trace_add("write", status_shown)

    # ---- options, grouped
    open_var = tk.BooleanVar(value=config.get("talk_open_chat", True))
    send_var = tk.BooleanVar(value=config.get("talk_send", False))
    close_var = tk.BooleanVar(value=config.get("talk_close", False))
    always_var = tk.BooleanVar(value=config.get("talk_always", False))
    sounds_var = tk.BooleanVar(value=config.get("talk_sounds", True))
    overlay_var = tk.BooleanVar(value=config.get("talk_overlay", True))
    wowonly_var = tk.BooleanVar(value=config.get("talk_wow_only", False))
    digits_var = tk.BooleanVar(value=config.get("talk_digits", True))

    def options_changed(*_):
        config["talk_open_chat"], config["talk_send"], config["talk_close"] = bool(open_var.get()), bool(send_var.get()), bool(close_var.get())
        config["talk_wow_only"], config["talk_digits"] = bool(wowonly_var.get()), bool(digits_var.get())
        config["talk_always"], config["talk_sounds"], config["talk_overlay"] = bool(always_var.get()), bool(sounds_var.get()), bool(overlay_var.get())
        save()
        voice.set_always(config["talk_always"], config.get("talk_mic"))
        if not config["talk_overlay"]:
            overlay_hide()

    def toggles(parent, items):
        for text, var, sub in items:
            cf_ui.toggle_row(parent, C, art, text, var, options_changed, sub)

    section(page, "Sending")
    b = body(page)
    toggles(b, [("Open chat when I press it", open_var, None),
                ("Send it when I let go", send_var, "Off: the line waits in chat until you send it"),
                ("Close chat after sending", close_var, None),
                ("Only type into WoW", wowonly_var, "Discord, a browser or any other window gets nothing")])
    _, right = cf_ui.row(b, C, "Wait before sending")
    grace_box = ttk.Combobox(right, values=["0 s", "0.25 s", "0.5 s", "0.75 s", "1 s", "1.5 s", "2 s", "3 s", "5 s"], state="readonly", width=7)
    grace_box.set("%g s" % config.get("talk_grace", 2))
    grace_box.pack(side="right")

    def grace_changed(*_):
        config["talk_grace"] = float(grace_box.get().split()[0])
        save()

    grace_box.bind("<<ComboboxSelected>>", grace_changed)

    section(page, "Listening")
    b = body(page)
    toggles(b, [("Always listening", always_var, "Wired / USB mic: catches the first word"),
                ("Sound cues", sounds_var, None),
                ("Show the words on screen", overlay_var, "A strip near the bottom while you talk")])

    # (10-24: WoW words - the engine learns the game's names and slang, and yours)
    wow_var = tk.BooleanVar(value=config.get("wow_words", True))

    def wow_changed(*_):
        config["wow_words"] = bool(wow_var.get())
        save()
        voice.set_words(config["wow_words"], config.get("custom_words", []))
        status_var.set("WoW words: %s." % ("On - game names, spells and chat slang are spelt the game's way"
                                           if config["wow_words"] else "Off - plain English"))

    def my_words():
        win = tk.Toplevel(root)
        win.title("My words")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        tk.Label(win, wraplength=380, justify="left",
                 text="Your own words, one per line: your characters, guild, friends, anything the game "
                      "should spell your way (e.g. Diail, Forever Guild).").pack(anchor="w", **pad)
        box = tk.Text(win, width=40, height=12, bg=C["pan2"], fg=C["ink"], insertbackground=C["ink"], relief="flat", bd=6)
        box.insert("1.0", chr(10).join(config.get("custom_words", [])))
        box.pack(fill="both", expand=True, **pad)

        def ok():
            import wow_vocab
            config["custom_words"] = wow_vocab.clean_custom(box.get("1.0", "end"))
            save()
            voice.set_words(config.get("wow_words", True), config["custom_words"])
            win.destroy()
            status_var.set("My words: %d saved%s." % (len(config["custom_words"]), "" if config.get("wow_words", True)
                                                       else " (turn WoW words on to use them)"))

        buttons = tk.Frame(win, bg=C["bg"])
        buttons.pack(fill="x", **pad)
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=ok).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=6)

    section(page, "Words")
    b = body(page)
    cf_ui.toggle_row(b, C, art, "WoW words", wow_var, wow_changed, "Zones, spells, LFG / OOM... spelt the game's way")
    _, right = cf_ui.row(b, C, "My words", "Your characters, guild, friends")
    ttk.Button(right, style="Ghost.TButton", text="Edit", command=my_words).pack(side="right")

    # (3.10, #cf-voice feedback 12-17) how the words are written
    import cf_text
    section(page, "Writing")
    b = body(page)
    _, right = cf_ui.row(b, C, "Text style", "Casual: all lowercase, no punctuation")
    style_box = ttk.Combobox(right, values=[n for _, n, _ in cf_text.STYLES], state="readonly", width=14)
    style_box.set(cf_text.STYLE_NAME.get(config.get("talk_style", "normal"), "Normal"))
    style_box.pack(side="right")

    def style_changed(*_):
        for k, n, sub in cf_text.STYLES:
            if n == style_box.get():
                config["talk_style"] = k
                status_var.set("Text style: %s - %s." % (n, sub))
        save()

    style_box.bind("<<ComboboxSelected>>", style_changed)
    toggles(b, [("Numbers as digits", digits_var, "\"pull in ten\" is typed \"pull in 10\"")])

    def swaps_editor():
        win = tk.Toplevel(root)
        win.title("Word swaps")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        tk.Label(win, wraplength=400, justify="left",
                 text="Swap words before they're typed, one per line: what it hears = what it types. "
                      "e.g.  them = dem,  you = ya,  are you = r u").pack(anchor="w", **pad)
        box = tk.Text(win, width=40, height=12, bg=C["pan2"], fg=C["ink"], insertbackground=C["ink"], relief="flat", bd=6)
        box.insert("1.0", chr(10).join(config.get("talk_swaps", [])))
        box.pack(fill="both", expand=True, **pad)

        def troll():
            box.insert("end", ("" if not box.get("1.0", "end").strip() else chr(10)) + chr(10).join(TROLL_SWAPS))

        def ok():
            config["talk_swaps"] = ["%s = %s" % (a, b_) for a, b_ in cf_text.parse_swaps(box.get("1.0", "end"))]
            save()
            win.destroy()
            status_var.set("Word swaps: %d saved." % len(config["talk_swaps"]))

        buttons = tk.Frame(win, bg=C["bg"])
        buttons.pack(fill="x", **pad)
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=ok).pack(side="left")
        ttk.Button(buttons, text="Cancel", command=win.destroy).pack(side="left", padx=6)
        ttk.Button(buttons, text="Add troll talk", style="Ghost.TButton", command=troll).pack(side="right")

    _, right = cf_ui.row(b, C, "Word swaps", "Your own: them = dem, you = ya ...")
    ttk.Button(right, style="Ghost.TButton", text="Edit", command=swaps_editor).pack(side="right")
    _, right = cf_ui.row(b, C, "Type it in", "Live translation: say it in your language, typed in another")
    tr_box = ttk.Combobox(right, state="readonly", width=18)
    tr_box.pack(side="right")

    def tr_refresh():
        lang = config.get("talk_language", "en")
        names = ["Same as I speak"] + [core.LANGUAGE_NAME[c] for c in core.translate_targets(lang)]
        tr_box.configure(values=names)
        target = config.get("talk_translate")
        if target not in core.translate_targets(lang):
            config["talk_translate"] = target = None
        tr_box.set(core.LANGUAGE_NAME[target] if target else names[0])

    def tr_changed(*_):
        pick = tr_box.get()
        target = None
        for c, n in core.LANGUAGES:
            if n == pick:
                target = c
        config["talk_translate"] = target
        save()
        voice.set_language(config.get("talk_language", "en"), target)
        eng = core.engine_to_load(config)
        voice.load(eng)
        show_language(flash=True)
        status_var.set(("Live translation: you speak %s, it's typed in %s (with %s)." % (
            core.LANGUAGE_NAME[config.get("talk_language", "en")], pick, core.ENGINE_SHORT.get(eng, eng)))
            if target else "Typed in the language you speak.")

    tr_box.bind("<<ComboboxSelected>>", tr_changed)
    tr_refresh()

    section(page, "Language and microphone")
    b = body(page)
    # (12-16) language + engine: one summary row; Change opens the language picker
    lang_row, lang_right = cf_ui.row(b, C, "Language", "")
    lang_sub = lang_row.winfo_children()[0].winfo_children()
    lang_title = lang_sub[0]
    lang_detail = tk.Label(lang_row.winfo_children()[0], text="", fg=C["dim"], bg=b["bg"], font=("Segoe UI", 9), anchor="w")
    lang_detail.pack(anchor="w")

    def show_language(flash=False):
        lang = config.get("talk_language", "en")
        eng = config["talk_model"]
        lang_title.configure(text="%s  \u00b7  %s" % (core.LANGUAGE_NAME.get(lang, lang), core.ENGINE_SHORT.get(eng, core.MODELS.get(eng, eng))))
        m = core.RANKING.get(lang, {}).get(eng)
        lang_detail.configure(text=("%.1f%% errors  \u00b7  %.1f s after you let go%s" % (m[0], m[1], "  \u00b7  \u2605 recommended" if eng == core.best_engine(lang) else ""))
                              if m else "Not tested on WoW lines yet")
        target = config.get("talk_translate")
        if target and core.translate_engine(lang, target, eng):
            using = core.engine_to_load(config)
            lang_detail.configure(text="Typed in %s  \u00b7  translated by %s" % (core.LANGUAGE_NAME[target], core.ENGINE_SHORT.get(using, using)))
        if flash:
            seq = [C["blue2"], C["blue"], C["ink"]]
            for i, col in enumerate(seq):
                root.after(140 * i, lambda c=col: lang_title.configure(fg=c))

    def apply_language(lang, eng):
        config["talk_language"], config["talk_model"] = lang, eng
        tr_refresh()
        voice.set_language(lang, config.get("talk_translate"))
        save()
        voice.load(core.engine_to_load(config))
        show_language(flash=True)

    if config["talk_model"] not in core.engines_for(config.get("talk_language", "en")):
        config["talk_model"] = core.best_engine(config.get("talk_language", "en"))
    picker = {"p": None}

    def open_picker():
        import cf_langpick
        if cf_langpick.Image is None:
            return
        picker["p"] = cf_langpick.Picker(root, C, art.s if art.ok else 1.0, config, voice, apply_language,
                                         on_close=lambda: show_language(flash=True))
        picker["p"].open()

    ttk.Button(lang_right, style="Ghost.TButton", text="Change", command=open_picker).pack(side="right")
    show_language()
    _, mic_right = cf_ui.row(b, C, "Microphone")
    mics = ["System default"] + [name for _, name in cf_voice.microphones()]
    mic_box = ttk.Combobox(mic_right, values=mics, state="readonly", width=30)
    mic_box.set(config["talk_mic"] if config["talk_mic"] in mics else "System default")

    def mic_changed(*_):
        config["talk_mic"] = None if mic_box.get() == "System default" else mic_box.get()
        save()
        if config.get("talk_always"):
            voice.set_always(False)
            voice.set_always(True, config["talk_mic"])

    mic_box.bind("<<ComboboxSelected>>", mic_changed)

    def test_mic():
        if config.get("talk_always"):
            voice.set_always(False)
        cf_voice.mic_test(config.get("talk_mic"), 3, lambda text: pads.out.put(("engine", text)))
        if config.get("talk_always"):
            root.after(3600, lambda: voice.set_always(True, config.get("talk_mic")))

    ttk.Button(mic_right, style="Ghost.TButton", text="Test", command=test_mic).pack(side="right")
    mic_box.pack(side="right", padx=(0, 8))

    # ---- app (3.11): start with Windows, close to the tray
    import cf_tray
    section(page, "App")
    b = body(page)
    frozen = bool(cf_tray.own_exe())
    autostart_var = tk.BooleanVar(value=cf_tray.starts_with_windows())
    traymode_var = tk.BooleanVar(value=config.get("close_to_tray", False))

    def app_changed():
        config["close_to_tray"] = bool(traymode_var.get())
        if frozen:
            try:
                cf_tray.start_with_windows(bool(autostart_var.get()))
            except Exception as err:
                status_var.set("Couldn't change Start with Windows: %s" % err)
        elif autostart_var.get():
            autostart_var.set(False)
            status_var.set("Start with Windows works in the downloaded app (CFButtonsAndVoice.exe).")
        save()

    cf_ui.toggle_row(b, C, art, "Start with Windows", autostart_var, app_changed, "Opens hidden in the tray when you sign in")
    cf_ui.toggle_row(b, C, art, "Close to the tray", traymode_var, app_changed,
                     "The X hides the window; it keeps working. Quit from the tray icon")

    # ---- gyro aim (3.11, owner 12-17): folded like the back buttons
    import cf_gyro
    gy_head = tk.Frame(page, bg=C["bg"])
    gy_head.pack(fill="x", padx=18, pady=(16, 2))
    tk.Frame(gy_head, bg=C["line"], height=1).pack(fill="x", pady=(0, 8))
    gy_fold = tk.Label(gy_head, text="", fg=C["gold"], bg=C["bg"], font=("Segoe UI Semibold", 9), cursor="hand2")
    gy_fold.pack(side="left")
    label(gy_head, "  turn the controller to move the mouse", fg=C["dim"]).pack(side="left")
    gy = tk.Frame(page, bg=C["bg"])
    gyro_status = tk.StringVar(value="Looking for a motion controller...")
    label(gy, var=gyro_status, fg=C["mut"]).pack(anchor="w", padx=18, pady=(4, 2))
    gb = body(gy)
    _, right = cf_ui.row(gb, C, "Gyro on", "Steam Input's Gyro to Mouse, without Steam")
    mode_box = ttk.Combobox(right, values=[t for _, t in cf_gyro.MODES], state="readonly", width=22)
    mode_box.set(dict(cf_gyro.MODES).get(config.get("gyro_mode", "off"), "Off"))
    mode_box.pack(side="right")
    _, right = cf_ui.row(gb, C, "Gyro button", "For \"while held\" / \"turns it on / off\": a back button with no key is best")
    gbtn_var = tk.StringVar(value=(config.get("gyro_button") or {}).get("label", "None"))
    ttk.Button(right, style="Ghost.TButton", textvariable=gbtn_var, command=lambda: learn_gyro()).pack(side="right")
    _, right = cf_ui.row(gb, C, "Speed", "Mouse pixels for each degree you turn")
    speed_box = ttk.Combobox(right, values=["4", "8", "12", "16", "20", "24", "32", "40", "48", "64"], state="readonly", width=6)
    speed_box.set("%g" % config.get("gyro_speed", 16))
    speed_box.pack(side="right")
    _, right = cf_ui.row(gb, C, "Left / right with")
    axis_box = ttk.Combobox(right, values=["Turn (yaw)", "Lean (roll)"], state="readonly", width=12)
    axis_box.set("Lean (roll)" if config.get("gyro_axis") == "roll" else "Turn (yaw)")
    axis_box.pack(side="right")
    gx_var = tk.BooleanVar(value=config.get("gyro_invert_x", False))
    gyy_var = tk.BooleanVar(value=config.get("gyro_invert_y", False))
    gwow_var = tk.BooleanVar(value=config.get("gyro_wow_only", True))
    gcenter_var = tk.BooleanVar(value=config.get("gyro_center", True))
    gclamp_var = tk.BooleanVar(value=config.get("gyro_clamp", True))

    def gyro_changed(*_):
        config["gyro_mode"] = {t: k for k, t in cf_gyro.MODES}.get(mode_box.get(), "off")
        config["gyro_speed"] = float(speed_box.get())
        config["gyro_axis"] = "roll" if axis_box.get().startswith("Lean") else "yaw"
        config["gyro_invert_x"], config["gyro_invert_y"] = bool(gx_var.get()), bool(gyy_var.get())
        config["gyro_wow_only"] = bool(gwow_var.get())
        config["gyro_center"], config["gyro_clamp"] = bool(gcenter_var.get()), bool(gclamp_var.get())
        save()

    for box in (mode_box, speed_box, axis_box):
        box.bind("<<ComboboxSelected>>", gyro_changed)
    cf_ui.toggle_row(gb, C, art, "Invert left / right", gx_var, gyro_changed)
    cf_ui.toggle_row(gb, C, art, "Invert up / down", gyy_var, gyro_changed)
    cf_ui.toggle_row(gb, C, art, "Only in WoW", gwow_var, gyro_changed, "Your desktop mouse stays still")
    cf_ui.toggle_row(gb, C, art, "Start in the middle", gcenter_var, gyro_changed,
                     "When gyro comes on, the pointer starts in the middle of WoW")
    cf_ui.toggle_row(gb, C, art, "Stay inside WoW", gclamp_var, gyro_changed, "The pointer can't slide out onto other screens")
    crow = tk.Frame(gy, bg=C["bg"])
    crow.pack(fill="x", padx=18, pady=(4, 0))
    ttk.Button(crow, style="Ghost.TButton", text="Calibrate", command=lambda: (gyro.calibrate(), status_var.set(
        "Calibrating: leave the controller lying still for 2 seconds..."))).pack(side="left")
    label(crow, "  if the mouse creeps by itself", fg=C["dim"]).pack(side="left")
    label(gy, "In WoW: Controller Forever > Party > Healing Stick > Moves With: Gyro. New in 3.11 and not tried "
              "on every pad yet - tell us how it feels. If Steam Input also has gyro on, turn one of them off.",
          fg=C["dim"], wraplength=520).pack(anchor="w", padx=18, pady=(6, 8))

    def show_gyro(show):
        config["show_gyro"] = bool(show)
        gy_fold.configure(text=("\u25be  GYRO AIM" if show else "\u25b8  GYRO AIM"))
        if show:
            gy.pack(fill="x", after=gy_head)
        else:
            gy.pack_forget()

    gy_fold.bind("<Button-1>", lambda _=None: (show_gyro(not config.get("show_gyro")), core.save_config(config)))
    show_gyro(config.get("show_gyro", False))

    def learn_gyro():
        pads.learning = "gyro"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press the button that turns gyro on (10 seconds)...")

    def gyro_learned(guid, device, button, kind, label_):
        config["gyro_button"] = {"guid": guid, "device": device, "button": button, "label": label_}
        gbtn_var.set(label_)
        if config.get("gyro_mode") not in ("button", "toggle"):
            mode_box.set(dict(cf_gyro.MODES)["button"])
        gyro_changed()
        status_var.set("Gyro button: %s." % label_)

    globals_box["gyro_learned"] = gyro_learned
    wow_cache = {"t": 0, "v": False}

    def gyro_on():
        mode = config.get("gyro_mode", "off")
        if mode == "off":
            return False
        if mode == "rt":
            on = any(d.get("rt") for d in pads.devices.values())
        elif mode == "lt":
            on = any(d.get("lt") for d in pads.devices.values())
        elif mode == "button":
            on = pads.gyro_held
        elif mode == "toggle":
            on = pads.gyro_toggled
        else:
            on = True
        if on and config.get("gyro_wow_only", True):
            now = time.time()
            if now - wow_cache["t"] > 0.5:
                wow_cache["t"], wow_cache["v"] = now, wow_in_front()
            on = wow_cache["v"]
        return on

    def gyro_in_wow():
        now = time.time()
        if now - wow_cache["t"] > 0.5:
            wow_cache["t"], wow_cache["v"] = now, wow_in_front()
        return wow_cache["v"]

    gyro = cf_gyro.Gyro(config, gyro_on, gyro_in_wow)
    if sys.platform == "win32":
        gyro.start()
    globals_box["gyro"] = gyro

    # ---- back buttons: folded away unless wanted (12-15: most players only use voice)
    back_head = tk.Frame(page, bg=C["bg"])
    back_head.pack(fill="x", padx=18, pady=(16, 2))
    tk.Frame(back_head, bg=C["line"], height=1).pack(fill="x", pady=(0, 8))
    fold = tk.Label(back_head, text="", fg=C["gold"], bg=C["bg"], font=("Segoe UI Semibold", 9), cursor="hand2")
    fold.pack(side="left")
    label(back_head, "  paddles / extra buttons as keys", fg=C["dim"]).pack(side="left")
    en_var = tk.BooleanVar(value=config.get("enabled", True))
    if art.ok:
        on_button = cf_ui.Switch(back_head, art, en_var, lambda: toggle())
    else:
        on_button = ttk.Checkbutton(back_head, variable=en_var, command=lambda: toggle())
    on_button.pack(side="right")
    label(back_head, var=on_var, fg=C["mut"]).pack(side="right", padx=(0, 8))
    globals_box["on_button"] = on_button
    back = tk.Frame(page, bg=C["bg"])

    label(back, var=devices_var, fg=C["mut"]).pack(anchor="w", padx=18, pady=(4, 2))
    import cf_binds
    # (3.11) live chips: each back button lights while it's held - see it work before WoW
    chips = tk.Frame(back, bg=C["bg"])
    chips.pack(fill="x", padx=18, pady=(2, 6))
    chip_box = {"w": {}, "held": set()}

    def build_chips():
        for w in chips.winfo_children():
            w.destroy()
        chip_box["w"] = {}
        names = [b_.get("name") for b_ in config["buttons"]]
        if not names:
            label(chips, "No back buttons yet.", fg=C["dim"]).pack(side="left")
        for n in names:
            w = tk.Label(chips, text=" %s " % n, fg=C["mut"], bg=C["pan"], font=("Segoe UI Semibold", 10),
                         highlightthickness=1, highlightbackground=C["line"], padx=6, pady=2)
            w.pack(side="left", padx=(0, 6))
            chip_box["w"][n] = w
        paint_chips()

    def paint_chips():
        for n, w in chip_box["w"].items():
            on = n in chip_box["held"]
            w.configure(fg=C["bg"] if on else C["mut"], bg=C["gold"] if on else C["pan"])

    def chip_held(guid, model, button, down):
        e = cf_binds.match_entry(config["buttons"], guid, model, button)
        if e:
            (chip_box["held"].add if down else chip_box["held"].discard)(e.get("name"))
            paint_chips()

    globals_box["chip_held"] = chip_held
    bb = tk.Frame(back, bg=C["bg"])
    bb.pack(fill="x", padx=18)
    tree = ttk.Treeview(bb, columns=("name", "key", "long", "double", "button", "device"), show="headings", height=3)
    for col, title, width in (("name", "Back button", 80), ("key", "Sends", 70), ("long", "Long press", 100),
                              ("double", "Double press", 100), ("button", "Controller button", 110), ("device", "Controller", 150)):
        tree.heading(col, text=title)
        tree.column(col, width=width, anchor="w")
    tree.pack(fill="x")
    bar = tk.Frame(back, bg=C["bg"])
    bar.pack(fill="x", padx=18, pady=(6, 0))
    bar2 = tk.Frame(back, bg=C["bg"])
    bar2.pack(fill="x", padx=18, pady=(4, 0))
    # (owner 12-17: Set Up Paddles "nothing happens" - its words showed up by the talk buttons, far above)
    label(back, var=status_var, fg=C["grn"], wraplength=520).pack(anchor="w", padx=18, pady=(4, 0))
    label(back, var=press_var, fg=C["mut"]).pack(anchor="w", padx=18, pady=(4, 0))

    # timing (Steam Input's long press time / double press gap)
    trow = tk.Frame(back, bg=C["bg"])
    trow.pack(fill="x", padx=18, pady=(6, 0))
    label(trow, "Long press after").pack(side="left")
    long_box = ttk.Combobox(trow, values=["250 ms", "300 ms", "400 ms", "500 ms", "700 ms", "1000 ms"], width=8, state="readonly")
    long_box.set("%d ms" % config.get("long_ms", cf_binds.LONG_MS))
    long_box.pack(side="left", padx=(6, 18))
    label(trow, "Double press within").pack(side="left")
    dbl_box = ttk.Combobox(trow, values=["150 ms", "200 ms", "250 ms", "300 ms", "400 ms"], width=8, state="readonly")
    dbl_box.set("%d ms" % config.get("double_ms", cf_binds.DOUBLE_MS))
    dbl_box.pack(side="left", padx=6)

    def times_changed(_=None):
        config["long_ms"] = int(long_box.get().split()[0])
        config["double_ms"] = int(dbl_box.get().split()[0])
        save()

    long_box.bind("<<ComboboxSelected>>", times_changed)
    dbl_box.bind("<<ComboboxSelected>>", times_changed)

    # (3.11) virtual controller: back buttons acting as LT / RT / LT + LB ... (Steam Input style)
    import cf_mirror
    import cf_hide
    vrow = tk.Frame(back, bg=C["bg"])
    vrow.pack(fill="x", padx=18, pady=(8, 0))
    vpad_var = tk.BooleanVar(value=config.get("virtual_pad", False))
    cf_ui.toggle_row(vrow, C, art, "Virtual controller", vpad_var, lambda: vpad_changed(),
                     "For back buttons that act as LT / RT / LT + LB...: WoW gets a copy of your pad")
    vstat_var = tk.StringVar(value="")
    vline = tk.Frame(back, bg=C["bg"])
    vline.pack(fill="x", padx=18)
    label(vline, var=vstat_var, fg=C["mut"], wraplength=400).pack(side="left")
    ttk.Button(vline, style="Ghost.TButton", text="Show my controller", command=lambda: (
        cf_hide.show_all(), vstat_var.set("Hiding is off: WoW sees your real controller again."))).pack(side="right")
    mirror = cf_mirror.Mirror()
    # (3.11, owner: "Add install button") the two free drivers it needs, one click
    import cf_drivers
    inst = {"busy": False, "q": queue.Queue()}
    inst_btn = ttk.Button(vline, style="Accent.TButton", text="Install Drivers", command=lambda: install_drivers())

    def drivers_shown():
        miss = cf_drivers.missing() if sys.platform == "win32" else []
        if miss and not inst["busy"]:
            inst_btn.pack(side="right", padx=(0, 6))
        else:
            inst_btn.pack_forget()
        return miss

    def install_drivers():
        if inst["busy"]:
            return
        inst["busy"] = True
        inst_btn.configure(state="disabled")

        def work():
            problems = cf_drivers.install_missing(lambda t: inst["q"].put(("say", t)))
            inst["q"].put(("done", problems))
        threading.Thread(target=work, daemon=True).start()

    def install_tick():
        try:
            while True:
                what, val = inst["q"].get_nowait()
                if what == "say":
                    vstat_var.set(val)
                else:
                    inst["busy"] = False
                    inst_btn.configure(state="normal")
                    left = drivers_shown()
                    if val:
                        vstat_var.set(" ".join(val))
                    elif left:
                        vstat_var.set("Still missing: %s." % ", ".join(d["name"] for d in left))
                    else:
                        vstat_var.set("Drivers installed. If an installer asked to restart Windows, do that first.")
                        if config.get("virtual_pad"):
                            vpad_start()
                    core.note("driver install: %s" % (val or "ok"))
        except queue.Empty:
            pass
        root.after(300, install_tick)

    root.after(300, install_tick)
    missing_now = drivers_shown()
    if missing_now:
        vstat_var.set("Needs %s (free drivers by Nefarius): click Install Drivers." %
                      " and ".join(d["name"] for d in missing_now))

    def vpad_start():
        exe = os.path.abspath(sys.executable)
        if drivers_shown():
            vstat_var.set("Needs %s first: click Install Drivers." % " and ".join(d["name"] for d in cf_drivers.missing()))
            return
        problem = cf_hide.setup(exe)
        if problem:
            vstat_var.set(problem)
            return
        # (the real pads are listed BEFORE the virtual one exists: it must never end up hidden too)
        paths = cf_hide.pick(cf_hide.gaming())
        if not mirror.start():
            vstat_var.set(mirror.problem)
            return
        pads.mirror = mirror
        cf_hide.hide(paths)
        core.note("virtual controller on; hid %d controller part(s) from games" % len(paths))
        vstat_var.set("On: WoW sees the virtual controller; your real one is hidden from games while this app "
                      "runs (%d part%s)." % (len(paths), "" if len(paths) == 1 else "s"))

    def vpad_stop():
        pads.mirror = None
        mirror.stop()
        cf_hide.show_all()
        vstat_var.set("Off.")

    def vpad_changed():
        config["virtual_pad"] = bool(vpad_var.get())
        save()
        if config["virtual_pad"]:
            vpad_start()
        else:
            vpad_stop()

    def turn_on_vpad():
        """(owner 12-17: set it up but the modifier didn't work - Virtual Controller was still off)
        Acts as needs the virtual controller: an Acts as saved turns it on."""
        if not config.get("virtual_pad"):
            vpad_var.set(True)
            vpad_changed()

    globals_box["vpad_stop"] = vpad_stop
    if config.get("virtual_pad"):
        root.after(2500, vpad_start)  # (after the real pads are found, so the new one is ours)
    elif cf_hide.cli() and cf_hide.hidden_now():
        cf_hide.show_all()  # (left on by a crash: show the real controller again)
    label(back, "Keep this app open while you play (minimised or in the tray is fine). Each press sends ONE key - "
                "no repeats or strings of keys. Every key here (also a long / double press or two together) is a "
                "back button slot in WoW: Controller Forever > Back Buttons, set up the slot shown and press it the "
                "same way.", fg=C["dim"], wraplength=520).pack(anchor="w", padx=18, pady=(6, 8))

    def show_back(show):
        config["show_back_buttons"] = bool(show)
        fold.configure(text=("\u25be  BACK BUTTONS" if show else "\u25b8  BACK BUTTONS"))
        if show:
            back.pack(fill="x", after=back_head)
        else:
            back.pack_forget()

    def fold_click(_=None):
        show_back(not config.get("show_back_buttons"))
        core.save_config(config)

    fold.bind("<Button-1>", fold_click)
    show_back(config.get("show_back_buttons", bool(config.get("buttons"))))
    tk.Frame(page, bg=C["bg"], height=10).pack(fill="x", side="bottom")

    def extra_text(b_, what):
        k, n = b_.get(what + "_key"), b_.get(what + "_name")
        return "%s (%s)" % (n, k) if k else "-"

    def refresh():
        tree.delete(*tree.get_children())
        for i, b_ in enumerate(config["buttons"]):
            tree.insert("", "end", iid="b%d" % i, values=(
                b_["name"] + ("  (toggle)" if b_.get("toggle") else ""),
                ("acts as " + __import__("cf_mirror").ACT_LABEL[b_["acts"]]) if b_.get("acts") else (b_["key"] or "pick Acts as"),
                extra_text(b_, "long"),
                extra_text(b_, "double"), ("Key " + core.key_name(b_["button"])) if b_.get("guid") == core.KEYBOARD
                else "Button %d" % (b_["button"] + 1), b_["device"]))
        for i, c in enumerate(config.get("chords", [])):
            tree.insert("", "end", iid="c%d" % i, values=(
                "%s (together)" % c["name"], c["key"], "-", "-", " + ".join(c.get("labels", [])), c.get("device", "")))
        tree.configure(height=max(3, min(8, len(config["buttons"]) + len(config.get("chords", [])))))
        build_chips()
        on = config.get("enabled", True)
        on_var.set("On" if on else "Off")
        if bool(en_var.get()) != bool(on):
            en_var.set(on)

    def save():
        core.save_config(config)
        pads.set_config(config)
        refresh()
        if "talk_label" in globals_box:
            globals_box["talk_label"]()

    def edit_button(entry, label_=None):
        """One back button: its slot, toggle, and long / double press (each a slot of its own)."""
        win = tk.Toplevel(root)
        win.title("Back button")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        lbl = lambda r, t: tk.Label(win, text=t, fg=C["ink"], bg=C["bg"]).grid(row=r, column=0, sticky="w", **pad)
        tk.Label(win, text="%s on %s" % (label_ or (core.key_name(entry["button"]) if entry.get("guid") == core.KEYBOARD
                                             else "Button %d" % (entry["button"] + 1)), entry["device"]),
                 fg=C["mut"], bg=C["bg"]).grid(row=0, column=0, columnspan=2, sticky="w", **pad)
        lbl(1, "Back button:")
        mine = [entry.get("name"), entry.get("long_name"), entry.get("double_name")]
        slots = cf_binds.free_slots(config, keep=mine)
        name_box = ttk.Combobox(win, values=slots, width=10, state="readonly")
        name_box.set(entry.get("name") or (slots[0] if slots else "L4"))
        name_box.grid(row=1, column=1, sticky="w", **pad)
        import cf_mirror
        lbl(2, "Acts as:")
        acts_b = ttk.Combobox(win, values=[lab for _, lab, _ in cf_mirror.ACTS], width=14, state="readonly")
        acts_b.set(cf_mirror.ACT_LABEL.get(entry.get("acts", ""), "Its own key"))
        acts_b.grid(row=2, column=1, sticky="w", **pad)
        lbl(3, "Long press:")
        long_b = ttk.Combobox(win, values=["Off"] + slots, width=10, state="readonly")
        long_b.set(entry.get("long_name") or "Off")
        long_b.grid(row=3, column=1, sticky="w", **pad)
        lbl(4, "Double press:")
        dbl_b = ttk.Combobox(win, values=["Off"] + slots, width=10, state="readonly")
        dbl_b.set(entry.get("double_name") or "Off")
        dbl_b.grid(row=4, column=1, sticky="w", **pad)
        tog = tk.BooleanVar(value=bool(entry.get("toggle")))
        ttk.Checkbutton(win, text="Toggle: press once to hold it down, again to let go", variable=tog).grid(
            row=5, column=0, columnspan=2, sticky="w", **pad)
        tk.Label(win, fg=C["dim"], bg=C["bg"], wraplength=360, justify="left",
                 text="Acts as LT / RT / LT + LB...: holds those on the virtual controller while you hold the back "
                      "button (needs Virtual Controller on; long / double press and toggle don't apply then). "
                      "With a long or double press set, a tap is sent when you let go. Toggle works only without "
                      "them.").grid(row=6, column=0, columnspan=2, sticky="w", **pad)
        msg = tk.Label(win, fg=C["red"], bg=C["bg"])
        msg.grid(row=7, column=0, columnspan=2, sticky="w", **pad)

        def ok():
            picks = [name_box.get(), long_b.get(), dbl_b.get()]
            real = [p for p in picks if p and p != "Off"]
            if len(real) != len(set(real)):
                msg.configure(text="Pick a different slot for each one.")
                return
            new = entry not in config["buttons"]
            acts_pick = {lab: k for k, lab, _ in cf_mirror.ACTS}.get(acts_b.get(), "")
            if entry.get("guid") == core.KEYBOARD:
                # (a key from iCUE / a keyboard: it can only act as controller buttons)
                if not acts_pick:
                    msg.configure(text="A key back button acts as LT / RT / LT + LB...: pick one in Acts as.")
                    return
                if new:
                    config["buttons"].append({"guid": core.KEYBOARD, "device": "Keyboard", "button": entry["button"],
                                              "key": None, "name": name_box.get(), "acts": acts_pick})
                else:
                    entry["name"], entry["acts"] = name_box.get(), acts_pick
                save()
                win.destroy()
                status_var.set("Saved: %s acts as %s on the virtual controller." % (
                    core.key_name(entry["button"]), cf_mirror.ACT_LABEL[acts_pick]))
                turn_on_vpad()
                return
            if new:
                key = cf_binds.free_key(config)
                if not key:
                    msg.configure(text="All 12 keys (F13 - F24) are in use. Remove one first.")
                    return
                core.add_button(config, entry["guid"], entry["device"], entry["button"], key, name_box.get())
                target = config["buttons"][-1]
            else:
                target = entry
                target["name"] = name_box.get()
            acts = {lab: k for k, lab, _ in cf_mirror.ACTS}.get(acts_b.get(), "")
            if acts:
                target["acts"] = acts
                root.after(100, turn_on_vpad)
            else:
                target.pop("acts", None)
            target["toggle"] = bool(tog.get()) and long_b.get() == "Off" and dbl_b.get() == "Off"
            if not target["toggle"]:
                target.pop("toggle", None)
            for what, box in (("long", long_b), ("double", dbl_b)):
                if not cf_binds.set_extra(config, target, what, box.get()):
                    msg.configure(text="All 12 keys (F13 - F24) are in use. Remove one first.")
                    save()
                    return
            save()
            win.destroy()
            extra = [target.get(w + "_name") for w in ("long", "double") if target.get(w + "_name")]
            status_var.set("Saved. In WoW: Controller Forever > Back Buttons > set up %s%s, pressing it the same way."
                           % (target["name"], (" and " + " / ".join(extra)) if extra else ""))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=8, column=0, **pad)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=8, column=1, **pad)

    def pick_key_and_name(guid, device, button, label_):
        for b_ in config["buttons"]:
            if b_["guid"] == guid and b_["button"] == button:
                return edit_button(b_, label_)
        edit_button({"guid": guid, "device": device, "button": button,
                     "name": "Xbox" if label_.startswith("Xbox") else core.next_free_name(config)}, label_)

    wiz = {"left": [], "seen": set()}

    def wizard_learned(guid, device, button, kind, label_):
        """Set Up Paddles: each press takes the next name; the same button twice is skipped."""
        if kind == "regular":
            status_var.set("That came in as %s - a normal button, or your controller copies it on that paddle "
                           "(then try its other modes, or Steam Input). Press the paddle for %s." % (label_, wiz["left"][0]))
            pads.learning = "wizard"
            learn_box["deadline"] = time.time() + 15
            return
        elif (guid, button) in wiz["seen"]:
            status_var.set("That paddle is set up already. Press another one.")
            return wizard_ask()
        elif guid == core.KEYBOARD:
            name = wiz["left"].pop(0)
            config["buttons"].append({"guid": core.KEYBOARD, "device": "Keyboard", "button": button, "key": None,
                                      "name": name, "acts": ""})
            wiz["seen"].add((guid, button))
            save()
        else:
            key = cf_binds.free_key(config)
            if not key:
                wiz["left"] = []
                status_var.set("All 12 keys are in use.")
                return
            name = wiz["left"].pop(0)
            core.add_button(config, guid, device, button, key, name)
            wiz["seen"].add((guid, button))
            save()
        wizard_ask()

    def wizard_ask():
        if not wiz["left"]:
            pads.learning = False
            keys = [b_["name"] for b_ in config["buttons"] if b_.get("guid") == core.KEYBOARD and not b_.get("acts")]
            status_var.set(("Paddles done. %s came in as keyboard keys (iCUE): double-click each and pick what it "
                            "acts as (RT + RB...), then turn Virtual Controller on." % ", ".join(keys)) if keys else
                           "Paddles done. In WoW: Controller Forever > Back Buttons > set them up (it asks for L4, "
                           "R4, L5, R5 in turn).")
            return
        pads.learning = "wizard"
        learn_box["deadline"] = time.time() + 15
        status_var.set("Press the paddle you want as %s (15 seconds; wait to stop)." % wiz["left"][0])

    def wizard():
        if not pads.devices:
            messagebox.showinfo(APP_NAME, "No controller found. Plug it in (or connect it) and try again.")
            return
        wiz["left"] = cf_binds.wizard_next(config)
        wiz["seen"] = {(b_["guid"], b_["button"]) for b_ in config["buttons"]}
        if not wiz["left"]:
            status_var.set("L4, R4, L5 and R5 are all set up already. Edit or remove one to change it.")
            return
        show_back(True)
        wizard_ask()

    chord_box = {"first": None}

    def chord_learned(guid, device, button, kind, label_):
        e = cf_binds.match_entry(config["buttons"], guid, device, button)
        if not e:
            pads.learning = False
            status_var.set("Two together works with back buttons you've added here. Add that one first.")
            return
        if chord_box["first"] is None:
            chord_box["first"] = (guid, device, button, e["name"])
            pads.learning = "chord"
            learn_box["deadline"] = time.time() + 10
            status_var.set("Now press the second back button (%s + ...)." % e["name"])
            return
        g1, d1, b1, n1 = chord_box["first"]
        chord_box["first"] = None
        if b1 == button:
            status_var.set("That's the same back button. Press + Two Together again.")
            return
        slots = cf_binds.free_slots(config)
        if not slots or not cf_binds.free_key(config):
            status_var.set("No free slot or key left. Remove one first.")
            return
        win = tk.Toplevel(root)
        win.title("Two together")
        win.configure(bg=C["bg"])
        win.transient(root)
        win.grab_set()
        tk.Label(win, text="%s + %s pressed together is:" % (n1, e["name"]), fg=C["ink"], bg=C["bg"]).grid(
            row=0, column=0, sticky="w", **pad)
        sb = ttk.Combobox(win, values=slots, width=10, state="readonly")
        sb.set(slots[0])
        sb.grid(row=0, column=1, **pad)

        def ok():
            c = cf_binds.add_chord(config, guid, device, [b1, button], [n1, e["name"]], sb.get())
            save()
            win.destroy()
            status_var.set("Saved: %s + %s sends %s. In WoW: Controller Forever > Back Buttons > set up %s, "
                           "pressing both together." % (n1, e["name"], c["key"], c["name"]))

        ttk.Button(win, text="Save", style="Accent.TButton", command=ok).grid(row=1, column=0, **pad)
        ttk.Button(win, text="Cancel", command=win.destroy).grid(row=1, column=1, **pad)

    def add_chord():
        if not config["buttons"]:
            status_var.set("Add two back buttons first.")
            return
        chord_box["first"] = None
        pads.learning = "chord"
        learn_box["deadline"] = time.time() + 10
        show_back(True)
        status_var.set("Press the first of the two back buttons (10 seconds)...")

    globals_box["wizard_learned"] = wizard_learned
    globals_box["chord_learned"] = chord_learned

    def add():
        if not pads.devices:
            messagebox.showinfo(APP_NAME, "No controller found. Plug it in (or connect it) and try again.")
            return
        pads.learning = "button"
        learn_box["deadline"] = time.time() + 10
        status_var.set("Press the back button now (10 seconds)...")
        show_back(True)

    def edit(_=None):
        sel = tree.selection()
        if sel and sel[0].startswith("b"):
            edit_button(config["buttons"][int(sel[0][1:])])

    tree.bind("<Double-1>", edit)

    def remove():
        for iid in sorted(tree.selection(), reverse=True):
            if iid.startswith("c"):
                cf_binds.remove_chord(config, int(iid[1:]))
            else:
                b_ = config["buttons"][int(iid[1:])]
                core.remove_button(config, b_["guid"], b_["button"])
        save()

    def toggle():
        config["enabled"] = bool(en_var.get())
        save()

    ttk.Button(bar, style="Accent.TButton", text="+ Add Back Button", command=add).pack(side="left")
    ttk.Button(bar, style="Accent.TButton", text="Set Up Paddles", command=wizard).pack(side="left", padx=6)
    ttk.Button(bar, style="Ghost.TButton", text="+ Two Together", command=add_chord).pack(side="left")
    ttk.Button(bar2, style="Ghost.TButton", text="Edit", command=edit).pack(side="left")
    ttk.Button(bar2, style="Ghost.TButton", text="Remove", command=remove).pack(side="left", padx=6)

    # The words on screen: a small always-on-top strip near the bottom
    # (a game in exclusive full screen hides it; borderless / windowed shows it).
    overlay = {"win": None, "label": None, "hide_at": 0}

    def overlay_show(text, seconds):
        if not config.get("talk_overlay", True):
            return
        try:
            if overlay["win"] is None:
                w = tk.Toplevel(root)
                w.overrideredirect(True)
                w.attributes("-topmost", True)
                w.attributes("-alpha", 0.88)
                w.configure(bg="#101418")
                lab = tk.Label(w, text="", font=("Segoe UI", 15), fg="#f3e6b8", bg="#101418", padx=18, pady=8, wraplength=900)
                lab.pack()
                overlay["win"], overlay["label"] = w, lab
            overlay["label"].configure(text=text)
            overlay["win"].update_idletasks()
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            ww, wh = overlay["win"].winfo_reqwidth(), overlay["win"].winfo_reqheight()
            overlay["win"].geometry("+%d+%d" % ((sw - ww) // 2, int(sh * 0.78) - wh // 2))
            overlay["win"].deiconify()
            overlay["win"].attributes("-topmost", True)
            overlay["hide_at"] = time.time() + seconds
        except Exception:
            pass

    def overlay_hide():
        try:
            if overlay["win"] is not None:
                overlay["win"].withdraw()
        except Exception:
            pass
        overlay["hide_at"] = 0

    voice = cf_voice.Voice(lambda text: pads.out.put(("engine", text)),
                           lambda text, took: pads.out.put(("heard", ('Heard: "%s"  (%.2f s)' % (text, took))
                                                            if text else "Heard nothing.")))
    pads.voice = voice
    voice.set_words(config.get("wow_words", True), config.get("custom_words", []))
    voice.set_language(config.get("talk_language", "en"), config.get("talk_translate"))
    voice.load(core.engine_to_load(config))
    if config.get("talk_always"):
        voice.set_always(True, config.get("talk_mic"))
    talk_label()
    globals_box["talk_label"] = talk_label

    tick = {}

    def poll():
        if pads.learning == "talk" and time.time() > learn_box["deadline"]:
            pads.learning = False
            status_var.set("Nothing came in. Press + Add Talk Button again, then the button or key you want.")
        elif pads.learning and time.time() > learn_box["deadline"]:
            pads.learning = False
            status_var.set("Nothing came in. This controller doesn't send that back button to Windows as its own "
                           "button - try its other modes (XInput / DInput / Switch), or set it up in Steam Input.")
        try:
            while True:
                msg = pads.out.get_nowait()
                if msg[0] == "devices":
                    devices_var.set("Controllers: " + (", ".join("%s (%d buttons)" % (n, c) for n, _, c in msg[1])
                                                     or "none found - plug one in"))
                elif msg[0] == "learned" and msg[6] == "talk":
                    _, guid, device, button, kind, label, _, mods = msg
                    status_var.set("")
                    pick_channel(guid, device, button, label, kind, mods)
                elif msg[0] == "talk":
                    heard_var.set(msg[1])
                    overlay_show(msg[1], 30)
                elif msg[0] == "overlay":
                    overlay_show(msg[1], 2.5)
                elif msg[0] == "heard":
                    heard_var.set(msg[1])
                elif msg[0] == "learned" and msg[6] == "wizard":
                    globals_box["wizard_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == "learned" and msg[6] == "chord":
                    globals_box["chord_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == "learned" and msg[6] == "gyro":
                    globals_box["gyro_learned"](msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == "held":
                    globals_box["chip_held"](msg[1], msg[2], msg[3], msg[4])
                elif msg[0] == "learned":
                    _, guid, device, button, kind, label, _, _ = msg
                    if kind == "regular":
                        status_var.set("That came in as %s. Your controller copies %s on that back button, so this app "
                                       "can't tell them apart. Try the controller's other modes (XInput / DInput / "
                                       "Switch), or its own app." % (label, label))
                    else:
                        status_var.set("")
                        pick_key_and_name(guid, device, button, label)
                elif msg[0] == "press":
                    _, device, label, key = msg
                    if device:
                        press_var.set("Last press: %s on %s%s" % (label, device, (" -> " + key) if key else ""))
                    elif key:
                        press_var.set("Sent %s (long / double press)" % key)
                elif msg[0] == "engine":
                    engine_var.set(msg[1])
                    low = msg[1].lower()
                    globals_box["engine_dot"].configure(fg=C["grn"] if "ready" in low else
                                                        C["red"] if ("didn't" in low or "couldn't" in low) else C["gold"])
                elif msg[0] == "error":
                    status_var.set(msg[1])
        except queue.Empty:
            pass
        if overlay["hide_at"] and time.time() > overlay["hide_at"]:
            overlay_hide()
        tick["n"] = tick.get("n", 0) + 1
        if tick["n"] % 40 == 1 and "gyro" in globals_box:  # (every 2 s: gyro status + battery)
            g = globals_box["gyro"]
            gyro_status.set(g.status)
            bat, low = [], []
            if g.battery:
                bat.append("%s %d%%%s" % (g.battery[0], g.battery[1], " (charging)" if g.battery[2] else ""))
                if g.battery[1] <= 15 and not g.battery[2]:
                    low.append(bat[-1])
            for slot, pct, wired in cf_gyro.xbox_battery():
                if pct is not None:
                    bat.append("Xbox pad %d%%" % pct)
                    if pct <= 15:
                        low.append(bat[-1])
            battery_var.set(("Battery: " + ", ".join(bat)) if bat else "")
            if low and not globals_box.get("low_told"):
                globals_box["low_told"] = True
                status_var.set("Controller battery low: " + ", ".join(low))
        if tick["n"] % 100 == 0:  # (every 5 s: a stuck engine load is retried)
            voice.ensure_loaded(core.engine_to_load(config))
        root.after(50, poll)

    def closing():
        try:
            voice.set_always(False)
        except Exception:
            pass
        pads.stopping = True
        pads.join(timeout=1)
        if "vpad_stop" in globals_box and config.get("virtual_pad"):
            globals_box["vpad_stop"]()
        if "gyro" in globals_box:
            globals_box["gyro"].stopping = True
        if tray_box.get("tray"):
            tray_box["tray"].stop()
        root.destroy()

    # (3.11) tray icon: click = show, right click = Show / Quit; the X hides when Close to the tray is on
    tray_box = {"q": queue.Queue()}
    if sys.platform == "win32":
        try:
            tray_box["tray"] = cf_tray.Tray("%s %s" % (APP_NAME, VERSION), lambda: tray_box["q"].put("show"),
                                            lambda: tray_box["q"].put("quit"))
            tray_box["tray"].start()
        except Exception as err:
            core.note("tray icon failed: %s" % err)

    def x_pressed():
        if config.get("close_to_tray") and tray_box.get("tray"):
            root.withdraw()
        else:
            closing()

    def tray_poll():
        try:
            while True:
                what = tray_box["q"].get_nowait()
                if what == "show":
                    root.deiconify()
                    root.lift()
                    root.focus_force()
                elif what == "quit":
                    closing()
                    return
        except queue.Empty:
            pass
        root.after(200, tray_poll)

    root.protocol("WM_DELETE_WINDOW", x_pressed)
    tray_poll()
    if "--tray" in sys.argv and tray_box.get("tray"):
        root.withdraw()  # (started with Windows: hidden in the tray)
    refresh()
    poll()
    # (the window opens as tall as the page, up to most of the screen)
    root.update_idletasks()
    want_h = min(page.winfo_reqheight(), int(root.winfo_screenheight() * 0.85))
    root.geometry("%dx%d" % (max(page.winfo_reqwidth(), 560), want_h))
    root.mainloop()


def self_test(sample, out_path):
    """--selftest sample.wav out.txt: the speech engine on a sample, the
    result written to out.txt. No window, no microphone, no keys."""
    import wave
    import numpy as np
    import cf_voice
    lines = []
    try:
        w = wave.open(sample)
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        heard = []
        v = cf_voice.Voice(lines.append, lambda text, took: heard.append((text, took)))
        v.load(sys.argv[sys.argv.index("--selftest") + 3] if len(sys.argv) > sys.argv.index("--selftest") + 3 else "tiny.en")
        for _ in range(1200):
            if v.model is not None or not v.loading:
                break
            time.sleep(0.1)

        class Done:
            def stop(self): pass
            def close(self): pass

        v.stream, v.chunks, v.started, v.held = Done(), [audio], time.time() - 5, True
        v.stop(lambda text: None)
        for _ in range(200):
            if heard:
                break
            time.sleep(0.05)
        lines.append("heard %r in %.2f s" % heard[0] if heard else "heard nothing")
        lines.append("microphones: %s" % ", ".join(n for _, n in cf_voice.microphones()))
    except Exception as err:
        lines.append("FAILED: %r" % (err,))
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(chr(10).join(lines))


def raw_scan(argv):
    """--rawscan [seconds] [out.txt]: the controller's raw HID reports,
    every change printed (and written to the file), sends nothing."""
    import cf_hid
    seconds = 15
    out_path = None
    for a in argv:
        if a.isdigit():
            seconds = int(a)
        elif a.lower().endswith(".txt"):
            out_path = a
    lines = []

    def say(text):
        print(text)
        lines.append(text)

    try:
        cf_hid.scan(seconds, say)
    except Exception as err:
        say("FAILED: %r" % (err,))
    if out_path:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(chr(10).join(lines))


if __name__ == "__main__":
    if "--rawscan" in sys.argv:
        raw_scan(sys.argv[sys.argv.index("--rawscan") + 1:])
    elif "--selftest" in sys.argv:
        i = sys.argv.index("--selftest")
        self_test(sys.argv[i + 1], sys.argv[i + 2])
    elif "--list" in sys.argv:
        list_controllers()
    else:
        if "--wait-pid" in sys.argv:  # (3.11: started by an update; the old copy is closing)
            import cf_update
            cf_update.wait_for(int(sys.argv[sys.argv.index("--wait-pid") + 1]))
        try:
            import cf_update
            cf_update.tidy()
        except Exception:
            pass
        main_window()
