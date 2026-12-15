"""CF Back Buttons - the logic, with nothing tied to a device or a window.

The app's one job: a back button the controller sends to Windows as a
button of its own (Elite paddles, DualSense Edge back buttons, extra
buttons on many pads in DInput mode) becomes a keyboard key WoW doesn't
use (F13 - F24). Controller Forever's back button setup takes those keys.

One press = one key, held as long as the button is held. Nothing else:
no macros, no repeats, no timing.
"""
import json
import os

# key name -> (virtual-key code, scan code) for SendInput
KEYS = {
    "F13": (0x7C, 0x64), "F14": (0x7D, 0x65), "F15": (0x7E, 0x66), "F16": (0x7F, 0x67),
    "F17": (0x80, 0x68), "F18": (0x81, 0x69), "F19": (0x82, 0x6A), "F20": (0x83, 0x6B),
    "F21": (0x84, 0x6C), "F22": (0x85, 0x6D), "F23": (0x86, 0x6E), "F24": (0x87, 0x76),
}
KEY_ORDER = ["F13", "F14", "F15", "F16", "F17", "F18", "F19", "F20", "F21", "F22", "F23", "F24"]

# CF's back button names, in the order they're offered
BUTTON_NAMES = ["L4", "R4", "L5", "R5", "Xbox", "E1", "E2", "E3", "E4"]

# SDL's names for a controller's regular buttons: a back button that comes
# in as one of these is a copy made inside the controller.
REGULAR = {
    "a": "A", "b": "B", "x": "X", "y": "Y", "back": "Select", "start": "Start",
    "leftstick": "L3", "rightstick": "R3", "leftshoulder": "LB", "rightshoulder": "RB",
    "dpup": "D-pad Up", "dpdown": "D-pad Down", "dpleft": "D-pad Left", "dpright": "D-pad Right",
    "lefttrigger": "LT", "righttrigger": "RT",
}
# SDL's names for buttons that are already extra: fine to use
# (the Xbox / Home button: games don't get it on Windows, so it's one to map too)
EXTRA = {"guide": "Xbox / Home button", "paddle1": "Paddle 1", "paddle2": "Paddle 2", "paddle3": "Paddle 3", "paddle4": "Paddle 4",
         "misc1": "Share / Capture", "touchpad": "Touchpad"}


def parse_mapping(mapping):
    """SDL controller mapping ({"a": "b0", "paddle1": "b11", ...}) ->
    {joystick button index: SDL name}. Axes and hats are left out."""
    out = {}
    if not isinstance(mapping, dict):
        return out
    for name, value in mapping.items():
        if isinstance(value, str) and value.startswith("b") and value[1:].isdigit():
            out[int(value[1:])] = str(name)
    return out


# The D-pad arrives as a "hat" (directions), not buttons: it gets button
# numbers of its own from 1000 up (10-18: "doesn't let me" pick it to talk).
HAT_BASE = 1000
HAT_DIRS = {1: "D-pad Up", 2: "D-pad Right", 4: "D-pad Down", 8: "D-pad Left"}


def hat_code(x, y):
    """SDL hat value (x, y) -> one direction code (0 = centred; diagonals pick the vertical)."""
    if y > 0:
        return 1
    if y < 0:
        return 4
    if x > 0:
        return 2
    if x < 0:
        return 8
    return 0


def hat_button(code):
    return HAT_BASE + code


def parse_axes(mapping):
    """SDL mapping -> {"lefttrigger": axis index, "righttrigger": axis index}
    (triggers are axes on most pads: "lefttrigger": "a4")."""
    import re
    out = {}
    if not isinstance(mapping, dict):
        return out
    for name in ("lefttrigger", "righttrigger"):
        value = mapping.get(name)
        m = re.match(r"a(\d+)", str(value or ""))
        if m:
            out[name] = int(m.group(1))
    return out


def mods_code(lt, rt):
    """Which triggers are held: "none", "lt", "rt" or "ltrt"."""
    if lt and rt:
        return "ltrt"
    if lt:
        return "lt"
    if rt:
        return "rt"
    return "none"


MODS_LABEL = {"none": "", "lt": "LT + ", "rt": "RT + ", "ltrt": "LT + RT + "}

# The triggers as buttons of their own (talk with LT alone): numbers from 2000.
TRIGGER_BUTTONS = {"lefttrigger": 2001, "righttrigger": 2002}
TRIGGER_LABEL = {2001: "LT", 2002: "RT"}


def classify(button, by_index):
    """What a pressed joystick button is: ("regular", "A") for a copy of a
    regular button, ("extra", label) for one that's its own button."""
    if button in TRIGGER_LABEL:
        return "regular", TRIGGER_LABEL[button]
    if button >= HAT_BASE:
        return "regular", HAT_DIRS.get(button - HAT_BASE, "D-pad")
    name = by_index.get(button)
    if name in REGULAR:
        return "regular", REGULAR[name]
    if name in EXTRA:
        return "extra", EXTRA[name]
    return "extra", "Button %d" % (button + 1)


# speech models, fastest first (timed 10-18 on a 4.5 s line, CPU: 0.18 / 0.37 / 1.04 s)
PARAKEET = "parakeet"
# (12-15: Moonshine medium trained on WoW lines; whole line in ~0.2 s vs Whisper small ~1.1 s,
# 7.7% vs 7.0% word errors on the WoW test set. Needs its folder in models/moonshine-wow.)
MOONWOW = "moonshine-wow"
# (10-24: named so the best choice is plain; Parakeet takes no WoW word hints, only the fix pass)
MODELS = {"tiny.en": "Fastest (Whisper tiny)", "base.en": "Better (Whisper base)",
          "small.en": "Accurate (Whisper small) - best for WoW words",
          MOONWOW: "Fast WoW (Moonshine, trained on WoW words)", PARAKEET: "Parakeet (no WoW word hints)"}

# Chat channels a talk button can speak to: what goes in front of the words.
# (Group and Whisper target are Controller Forever's own commands - the
# addon knows your group and your target: raid / instance / party / say,
# and the player you target or the last one who whispered you.)
CHANNELS = [("group", "Group (auto)", "/cfchat "), ("default", "Chat's own", ""), ("say", "Say", "/s "), ("party", "Party", "/p "),
            ("raid", "Raid", "/raid "), ("guild", "Guild", "/g "), ("instance", "Instance", "/i "), ("yell", "Yell", "/y "),
            ("reply", "Reply", "/r "), ("general", "General", "/1 "), ("target", "Whisper target", "/cfw ")]
CHANNEL_PREFIX = {key: prefix for key, _, prefix in CHANNELS}
CHANNEL_LABEL = {key: label for key, label, _ in CHANNELS}
# Said at the start of a line: "party we're ready" -> /p we're ready
VOICE_CHANNELS = {"say": "say", "party": "party", "raid": "raid", "guild": "guild", "instance": "instance",
                  "yell": "yell", "shout": "yell", "reply": "reply", "group": "group", "general": "general",
                  "whisper": "target", "tell": "target"}
CANCEL_WORDS = ("cancel", "never mind", "nevermind", "scratch that", "forget it")


def route_text(text, channel="default"):
    """(pure) The line to put in chat: the button's channel in front, or the
    channel said first ("raid pull in ten"); "whisper Bob hi" -> /w Bob hi;
    a cancel word alone -> None (nothing goes in)."""
    import re
    text = (text or "").strip()
    if not text:
        return None
    plain = re.sub(r"[^a-z0-9' ]", " ", text.lower())
    plain = " ".join(plain.split())
    if plain in CANCEL_WORDS:
        return None
    words = text.split()
    first = re.sub(r"[^a-z]", "", words[0].lower()) if words else ""
    if first in VOICE_CHANNELS:
        wanted = VOICE_CHANNELS[first]
        rest = words[1:]
        rest_text = " ".join(rest).strip()
        if not rest_text:
            return None
        return CHANNEL_PREFIX.get(wanted, "") + rest_text[0].upper() + rest_text[1:]
    return CHANNEL_PREFIX.get(channel, "") + text
# (nudges the speech model toward game words; the old short prompt - now
# wow_vocab.build_prompt makes the real one, this is kept for anything that
# still reads it)
WOW_WORDS =("Say. Yell. Shout. Party. Raid. Guild. General. Group. Whisper. Cancel. "
             "WoW chat: heal, healer, tank, pull, mana, buff, LFG, dungeon, quest, mob, loot, invite, ready, AFK, brb, ty, gg.")


# (10-20, user: paddles that iCUE turns into F keys weren't seen as talk
# buttons) F1 - F24 can be talk buttons too: device KEYBOARD, button = the
# key's Windows code.
KEYBOARD = "keyboard"
F_KEYS = dict((0x70 + i, "F%d" % (i + 1)) for i in range(24))


def keyboard_talk_keys(config):
    """The F keys that are talk buttons."""
    return sorted(t["button"] for t in config.get("talks", []) if t.get("guid") == KEYBOARD and t["button"] in F_KEYS)


def key_changes(before, now):
    """(downs, ups) between two sets of keys held."""
    return sorted(now - before), sorted(before - now)


def set_talk(config, guid, device, button, label, channel="default", mods="none"):
    """A talk button (one per controller button and trigger combination).
    With no trigger held it's "none": LT + that button is a different one
    (10-18: LT + D-pad Left still talked). It's a back button no longer if
    it was one."""
    remove_button(config, guid, button)
    mods = mods if mods in MODS_LABEL else "none"
    config["talks"] = [t for t in config.get("talks", []) if not (t["guid"] == guid and t["button"] == button and t.get("mods", "none") == mods)]
    config["talks"].append({"guid": guid, "device": device, "button": button, "label": MODS_LABEL[mods] + label,
                            "channel": channel if channel in CHANNEL_PREFIX else "default", "mods": mods})
    return config


def remove_talk(config, guid, button, mods=None):
    config["talks"] = [t for t in config.get("talks", [])
                       if not (t["guid"] == guid and t["button"] == button and (mods is None or t.get("mods", "none") == mods))]
    return config


def is_talk(config, guid, button, mods="none"):
    """The talk entry for this button with these triggers held, or None."""
    for t in config.get("talks", []):
        if t["guid"] == guid and t["button"] == button and t.get("mods", "none") == mods:
            return t
    return None


def clean_text(text):
    """What the speech model heard, ready to type: one line, no [noise] tags,
    nothing chat would cut (|, the game's colour codes)."""
    import re
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", str(text or ""))
    text = text.replace("|", " ").replace(chr(10), " ").replace(chr(13), " ")
    # (10-18: the game showed "hey, ????????" - only plain characters are typed)
    import unicodedata
    text = unicodedata.normalize("NFKD", text)
    text = text.replace(chr(8217), "'").replace(chr(8216), "'").replace(chr(8220), '"').replace(chr(8221), '"').replace(chr(8212), "-").replace(chr(8211), "-")
    text = "".join(ch for ch in text if 32 <= ord(ch) < 127)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:255]


def config_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, "CFBackButtons", "config.json")


def load_config(path=None):
    path = path or config_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    buttons = []
    for b in data.get("buttons", []) if isinstance(data, dict) else []:
        if (isinstance(b, dict) and isinstance(b.get("guid"), str) and isinstance(b.get("button"), int)
                and b.get("key") in KEYS):
            buttons.append({"guid": b["guid"], "device": str(b.get("device", "")), "button": b["button"],
                            "key": b["key"], "name": str(b.get("name", ""))})
    data = data if isinstance(data, dict) else {}
    talks = []
    raw_talks = data.get("talks") if isinstance(data.get("talks"), list) else []
    if not raw_talks and isinstance(data.get("talk"), dict):
        raw_talks = [data["talk"]]
    for talk in raw_talks:
        if isinstance(talk, dict) and isinstance(talk.get("guid"), str) and isinstance(talk.get("button"), int):
            channel = talk.get("channel") if talk.get("channel") in CHANNEL_PREFIX else "default"
            mods = talk.get("mods") if talk.get("mods") in MODS_LABEL else "none"
            talks.append({"guid": talk["guid"], "device": str(talk.get("device", "")), "button": talk["button"],
                          "label": str(talk.get("label", "")), "channel": channel, "mods": mods})
    return {"version": 1, "enabled": data.get("enabled") is not False, "buttons": buttons,
            "talks": talks,
            "talk_always": data.get("talk_always") is True,
            "talk_grace": data.get("talk_grace") if isinstance(data.get("talk_grace"), (int, float)) and 0 <= data.get("talk_grace") <= 10 else 2,
            "talk_sounds": data.get("talk_sounds") is not False,
            "talk_overlay": data.get("talk_overlay") is not False,
            "talk_open_chat": data.get("talk_open_chat") is not False,
            "talk_send": data.get("talk_send") is True,
            "talk_close": data.get("talk_close") is True,
            "talk_model": data.get("talk_model") if data.get("talk_model") in MODELS else "tiny.en",
            # (10-24: WoW words - the engines learn the game's names and slang,
            # plus the player's own: character, guild, friends)
            "wow_words": data.get("wow_words") is not False,
            "custom_words": _clean_words(data.get("custom_words")),
            "talk_mic": data.get("talk_mic") if isinstance(data.get("talk_mic"), str) else None,
            # (12-15: the Back Buttons part is folded away unless shown, or back buttons are set up)
            "show_back_buttons": data["show_back_buttons"] if isinstance(data.get("show_back_buttons"), bool) else bool(buttons)}


def _clean_words(words):
    """The player's own words from the settings: a list of plain names."""
    import wow_vocab
    return wow_vocab.clean_custom(words if isinstance(words, (list, str)) else [])


def save_config(config, path=None):
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    os.replace(tmp, path)


def next_free_key(config):
    used = {b["key"] for b in config["buttons"]}
    for key in KEY_ORDER:
        if key not in used:
            return key
    return None


def next_free_name(config):
    used = {b["name"] for b in config["buttons"]}
    for name in BUTTON_NAMES:
        if name not in used:
            return name
    return "Back %d" % (len(config["buttons"]) + 1)


def add_button(config, guid, device, button, key, name):
    """Adds (or moves) a back button. One raw button has one key, and one
    key belongs to one button."""
    if key not in KEYS:
        raise ValueError("not a key this app sends: %r" % (key,))
    if is_talk(config, guid, button):
        remove_talk(config, guid, button)
    config["buttons"] = [b for b in config["buttons"]
                         if not (b["guid"] == guid and b["button"] == button) and b["key"] != key]
    config["buttons"].append({"guid": guid, "device": device, "button": button, "key": key, "name": name})
    return config


def remove_button(config, guid, button):
    config["buttons"] = [b for b in config["buttons"] if not (b["guid"] == guid and b["button"] == button)]
    return config


class Mapper:
    """Button events -> key presses. send(key, down) does the pressing."""

    def __init__(self, config, send):
        self.config = config
        self.send = send
        self.held = {}  # (guid, button) -> key

    def lookup(self, guid, button):
        for b in self.config["buttons"]:
            if b["guid"] == guid and b["button"] == button:
                return b["key"]
        return None

    def button(self, guid, button, down):
        """Returns the key it pressed / let go, or None."""
        spot = (guid, button)
        if down:
            if not self.config.get("enabled", True) or spot in self.held:
                return None
            key = self.lookup(guid, button)
            if key is None:
                return None
            self.held[spot] = key
            self.send(key, True)
            return key
        key = self.held.pop(spot, None)
        if key is not None:
            self.send(key, False)
        return key

    def release_device(self, guid):
        for spot in [s for s in self.held if s[0] == guid]:
            self.send(self.held.pop(spot), False)

    def release_all(self):
        for spot in list(self.held):
            self.send(self.held.pop(spot), False)


# (10-20: a player's talk button heard them but typed nothing, even in
# Notepad) Every talk step goes in talk_log.txt next to the settings, the
# newest TALK_LOG_LINES lines, so it can be sent back.
TALK_LOG_LINES = 300


def talk_log_path():
    if os.environ.get("CF_TALK_LOG"):
        return os.environ["CF_TALK_LOG"]
    return os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "CFBackButtons", "talk_log.txt")


def note(text):
    import time
    path = talk_log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = []
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        lines.append(time.strftime("%m-%d %H:%M:%S") + "  " + str(text))
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines[-TALK_LOG_LINES:]) + "\n")
    except Exception:
        pass


def windows_sender():
    """SendInput on Windows: the key's virtual-key and scan code, down or up."""
    import ctypes
    from ctypes import wintypes

    ULONG_PTR = ctypes.c_size_t

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    KEYEVENTF_KEYUP = 0x0002
    # (10-20 log: the paste died on a player's PC) The clipboard calls hand
    # back 64-bit handles and addresses: without these Python cut them to 32
    # bits, which works on some PCs and crashes on others.
    kernel32.GlobalAlloc.restype, kernel32.GlobalAlloc.argtypes = ctypes.c_void_p, [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype, kernel32.GlobalLock.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype, kernel32.GlobalUnlock.argtypes = wintypes.BOOL, [ctypes.c_void_p]
    kernel32.GlobalFree.restype, kernel32.GlobalFree.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    user32.OpenClipboard.restype, user32.OpenClipboard.argtypes = wintypes.BOOL, [ctypes.c_void_p]
    user32.SetClipboardData.restype, user32.SetClipboardData.argtypes = ctypes.c_void_p, [wintypes.UINT, ctypes.c_void_p]
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]

    def foreground():
        """The window in front (where the keys go), for the log."""
        try:
            hwnd = user32.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(hwnd, buf, 256)
            return buf.value or "(no title)"
        except Exception:
            return "?"

    def sent(what, count, done):
        """SendInput's answer: how many of the key presses Windows took."""
        if done != count:
            note("%s: Windows took %d of %d key presses (error %d) - in front: %s"
                 % (what, done, count, ctypes.get_last_error(), foreground()))
        return done

    KEYEVENTF_UNICODE = 0x0004

    def paste(text, enter_after=False, close_after=False):
        """Puts text on the clipboard and presses Ctrl+V (10-18: typing the
        letters one by one showed as ???? in the game after the first word),
        then Enter if asked."""
        GMEM_MOVEABLE, CF_UNICODETEXT = 0x0002, 13
        data = text.encode("utf-16-le") + bytes(2)
        if not user32.OpenClipboard(None):
            note("clipboard busy (error %d): typing the letters instead" % ctypes.get_last_error())
            return typing(text, enter_after)
        try:
            user32.EmptyClipboard()
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            ptr = kernel32.GlobalLock(handle) if handle else None
            if not ptr:
                note("clipboard memory refused (error %d): typing the letters instead" % ctypes.get_last_error())
                if handle:
                    kernel32.GlobalFree(handle)
                user32.CloseClipboard()
                return typing(text, enter_after)
            ctypes.memmove(ptr, data, len(data))
            kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                note("clipboard didn't take it (error %d)" % ctypes.get_last_error())
        finally:
            user32.CloseClipboard()
        # Ctrl down, V down, V up, Ctrl up
        items = []
        for vk, scan, flags in ((0x11, 0x1D, 0), (0x56, 0x2F, 0), (0x56, 0x2F, KEYEVENTF_KEYUP), (0x11, 0x1D, KEYEVENTF_KEYUP)):
            inp = INPUT(type=1)
            inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
            items.append(inp)
        arr = (INPUT * len(items))(*items)
        done = sent("paste (Ctrl+V)", len(items), user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))
        note("pasted %d letters (Windows took %d of 4 presses) into: %s" % (len(text), done, foreground()))
        if enter_after:
            import time
            time.sleep(0.12)
            tap(0x0D, 0x1C)
            # (10-18: some chat styles keep the box open after Enter)
            if close_after:
                time.sleep(0.12)
                tap(0x1B, 0x01)

    def typing(text, enter_after=False):
        """Types text as characters (one SendInput call), then Enter if asked."""
        items = []
        for ch in text:
            code = ord(ch)
            units = [code] if code < 0x10000 else [0xD800 + ((code - 0x10000) >> 10), 0xDC00 + ((code - 0x10000) & 0x3FF)]
            for unit in units:
                for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                    inp = INPUT(type=1)
                    inp.u.ki = KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags, time=0, dwExtraInfo=0)
                    items.append(inp)
        if items:
            arr = (INPUT * len(items))(*items)
            sent("typing", len(items), user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))
        if enter_after:
            tap(0x0D, 0x1C)

    def tap(vk, scan):
        for flags in (0, KEYEVENTF_KEYUP):
            inp = INPUT(type=1)
            inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
            sent("key %d" % vk, 1, user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)))

    def send(key, down):
        if key == "TYPE":
            # (any failure goes in the log, and the letters are typed instead)
            try:
                return paste(*down)
            except Exception as err:
                note("paste failed: %r - typing the letters instead" % (err,))
                return typing(down[0], down[1] if len(down) > 1 else False)
        if key == "TYPE_LETTERS":
            return typing(*down)
        if key == "ENTER":
            return tap(0x0D, 0x1C)
        if key == "ESCAPE":
            return tap(0x1B, 0x01)
        vk, scan = KEYS[key]
        inp = INPUT(type=1)
        inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0 if down else KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    send.user32, send.kernel32 = user32, kernel32
    return send
