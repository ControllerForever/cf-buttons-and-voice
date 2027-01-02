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
import re
import threading
import time

# key name -> (virtual-key code, scan code) for SendInput
KEYS = {
    "F13": (0x7C, 0x64), "F14": (0x7D, 0x65), "F15": (0x7E, 0x66), "F16": (0x7F, 0x67),
    "F17": (0x80, 0x68), "F18": (0x81, 0x69), "F19": (0x82, 0x6A), "F20": (0x83, 0x6B),
    "F21": (0x84, 0x6C), "F22": (0x85, 0x6D), "F23": (0x86, 0x6E), "F24": (0x87, 0x76),
}
KEY_ORDER = ["F13", "F14", "F15", "F16", "F17", "F18", "F19", "F20", "F21", "F22", "F23", "F24"]

# CF's back button names, in the order they're offered
BUTTON_NAMES = ["L4", "R4", "L5", "R5", "Xbox", "E1", "E2", "E3", "E4", "G1", "G2", "G3", "G4", "G5"]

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
    # (3.11: the sticks too, for the virtual controller's copy)
    for name in ("lefttrigger", "righttrigger", "leftx", "lefty", "rightx", "righty"):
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
# (12-16: other languages - Whisper's multilingual models; Parakeet v3 is multilingual already)
MODELS.update({"small": "Whisper small (multilingual)", "medium": "Whisper medium (multilingual)",
               "large-v3-turbo": "Whisper turbo (multilingual)",
               "canary": "Canary 1B (NVIDIA, European languages)", "gigaam": "GigaAM v3 (Russian)",
               "moonshine-ja": "Moonshine (Japanese)", "moonshine-zh": "Moonshine (Chinese)"})
CANARY_LANGS = {"en", "de", "nl", "fr", "es", "it", "pt", "ru", "sv"}

# Languages the app hears. (code, name shown, engines that can do it)
LANGUAGES = [("en", "English"), ("de", "Deutsch"), ("nl", "Nederlands"), ("sv", "Svenska"), ("fr", "Fran\u00e7ais"), ("es", "Espa\u00f1ol"),
             ("it", "Italiano"), ("pt", "Portugu\u00eas"), ("ru", "\u0420\u0443\u0441\u0441\u043a\u0438\u0439"),
             ("zh", "\u4e2d\u6587"), ("ko", "\ud55c\uad6d\uc5b4"), ("ja", "\u65e5\u672c\u8a9e")]
LANGUAGE_NAME = dict(LANGUAGES)
# (12-16) the language picker: greeting, a line to try (it shows the channel words), tile colour
LANG_INFO = {
    "en": ("Hello", "Party, ready to pull", "#4aa8ff"),
    "de": ("Hallo", "Gruppe, wir sind bereit", "#e0b04a"),
    "nl": ("Hoi", "Groep, we zijn klaar", "#ff9f43"),
    "sv": ("Hej", "Grupp, vi \u00e4r redo", "#ffd54f"),
    "fr": ("Bonjour", "Groupe, on y va", "#6c8cff"),
    "es": ("Hola", "Grupo, estamos listos", "#ff8a5c"),
    "it": ("Ciao", "Gruppo, siamo pronti", "#5fd38d"),
    "pt": ("Ol\u00e1", "Grupo, estamos prontos", "#3fcf9f"),
    "ru": ("\u041f\u0440\u0438\u0432\u0435\u0442", "\u0413\u0440\u0443\u043f\u043f\u0430, \u043c\u044b \u0433\u043e\u0442\u043e\u0432\u044b", "#c88cff"),
    "zh": ("\u4f60\u597d", "\u961f\u4f0d \u6211\u4eec\u51c6\u5907\u597d\u4e86", "#ff6b6b"),
    "ko": ("\uc548\ub155\ud558\uc138\uc694", "\ud30c\ud2f0 \uc900\ube44\ub410\uc5b4\uc694", "#5ac8fa"),
    "ja": ("\u3053\u3093\u306b\u3061\u306f", "\u30d1\u30fc\u30c6\u30a3\u30fc \u6e96\u5099\u3067\u304d\u305f", "#ff7eb6"),
}
ENGINE_SHORT = {"tiny.en": "Whisper tiny", "base.en": "Whisper base", "small.en": "Whisper small",
                "moonshine-wow": "Fast WoW", "parakeet": "Parakeet", "small": "Whisper small",
                "medium": "Whisper medium", "large-v3-turbo": "Whisper turbo", "canary": "Canary",
                "gigaam": "GigaAM", "moonshine-ja": "Moonshine", "moonshine-zh": "Moonshine"}
PARAKEET_LANGS = {"en", "de", "nl", "fr", "es", "it", "pt", "ru", "sv"}
NO_SPACE_LANGS = {"zh", "ja"}


# (12-16) Measured on our WoW test lines (work/voice-bench): per language,
# engine -> (error %, seconds after you let go). WER, or CER for zh / ja / ko.
# (3.10, 12-17: Whisper small nl / fr / it / pt and Parakeet nl scaled by the gain the
# new WoW words prompt / fix pass gave on the same clips - work/voice-bench/ml/bp_results_1217.txt;
# medium / turbo get the prompt too but weren't measured again)
RANKING = {
    "en": {MOONWOW: (7.7, 0.19), "small.en": (7.0, 1.13), PARAKEET: (9.4, 0.41)},
    "de": {"medium": (3.3, 3.31), PARAKEET: (3.9, 0.45), "large-v3-turbo": (3.9, 5.17), "small": (4.1, 1.38), "canary": (4.5, 0.87)},
    "nl": {"large-v3-turbo": (7.5, 4.21), "medium": (10.9, 3.07), "small": (8.5, 1.14), PARAKEET: (11.4, 0.41), "canary": (18.0, 0.56)},
    # (3.10, 12-17: Svenska, 90 lines from 3 ElevenLabs Swedish voices; small and Parakeet
    # with the WoW words prompt / fixes - those fixes come from these lines, so optimistic)
    "sv": {"large-v3-turbo": (12.9, 6.20), "small": (16.2, 1.41), "medium": (17.7, 4.05), PARAKEET: (21.3, 0.45), "canary": (25.1, 0.62)},
    "fr": {"large-v3-turbo": (6.4, 5.16), PARAKEET: (7.2, 0.45), "canary": (7.5, 0.88), "medium": (8.8, 2.75), "small": (8.2, 1.26)},
    "es": {"large-v3-turbo": (4.0, 5.17), "medium": (4.6, 3.00), PARAKEET: (5.1, 0.44), "small": (5.6, 1.26), "canary": (6.0, 0.89)},
    "it": {"large-v3-turbo": (0.6, 5.00), "medium": (1.6, 2.76), "canary": (3.5, 0.77), PARAKEET: (5.3, 0.48), "small": (4.4, 1.26)},
    "pt": {"large-v3-turbo": (7.1, 6.78), "canary": (10.3, 0.71), "medium": (10.3, 2.72), PARAKEET: (10.5, 0.52), "small": (7.8, 1.26)},
    "ru": {"large-v3-turbo": (5.4, 9.09), "medium": (6.3, 2.89), "gigaam": (8.2, 0.21), PARAKEET: (8.8, 0.50), "canary": (9.1, 0.74), "small": (13.2, 1.26)},
    "zh": {"large-v3-turbo": (23.9, 8.61), "moonshine-zh": (27.3, 0.11), "medium": (34.6, 3.01), "small": (41.1, 1.25)},
    "ko": {"large-v3-turbo": (3.7, 8.01), "medium": (4.9, 3.11), "small": (5.8, 1.24)},
    "ja": {"large-v3-turbo": (10.4, 5.09), "moonshine-ja": (11.9, 0.27), "medium": (12.4, 2.84), "small": (15.5, 1.28)},
}
# One version for the Windows app and the Steam Deck plugin: both update together (owner 12-16)
VERSION = "3.21"


class WaitingLine:
    """(12-18, 24ourcity / abigtoe) "Send when I let go" off: the line sits in
    the open chat box, and the next talk press sends it. The app can't see
    WoW's chat box, so a line counts as waiting for a short time only, and not
    after A / B (pad) or Enter / Escape (keyboard) sent or closed it."""
    KEEP = 30  # seconds

    def __init__(self, now=time.monotonic):
        self.now, self.at, self.line = now, None, ""

    def put(self, line=""):
        self.at, self.line = self.now(), line

    def clear(self):
        self.at = None

    def waiting(self):
        return self.at is not None and self.now() - self.at < self.KEEP

    def take(self):
        """A line is waiting (and no longer is)."""
        was = self.waiting()
        self.at = None
        return was


class TapOrHold:
    """(3.13, weakdayz) The talk button with a line waiting in chat: a tap sends it, a hold deletes it.
    on_hold() runs as soon as it's a hold; up() is True when it was only a tap."""
    HOLD = 0.5  # seconds

    def __init__(self):
        self.lock, self.timer = threading.Lock(), None

    def down(self, on_hold):
        def fire():
            with self.lock:
                if self.timer is not timer:
                    return  # (let go just now: a tap)
                self.timer = None
            on_hold()
        timer = threading.Timer(self.HOLD, fire)
        timer.daemon = True
        with self.lock:
            self.timer = timer
        timer.start()

    def up(self):
        with self.lock:
            timer, self.timer = self.timer, None
        if timer is None:
            return False
        timer.cancel()
        return True


class Latch:
    """(3.20, lucidquasar) "Press once to start, again to stop": listening goes on after the button is let go.
    Forgotten, it doesn't listen forever: forgotten() runs after LIMIT, and off() is None from then on."""
    LIMIT = 60  # seconds (WoW's chat box is full long before)

    def __init__(self):
        self.lock, self.timer, self.channel, self.at = threading.Lock(), None, None, None

    def on(self, channel, forgotten):
        def fire():
            with self.lock:
                if self.timer is not timer:
                    return  # (stopped just now)
            forgotten()
        timer = threading.Timer(self.LIMIT, fire)
        timer.daemon = True
        with self.lock:
            self.timer, self.channel, self.at = timer, channel, time.monotonic()
        timer.start()

    def off(self):
        """The channel it was listening for, or None when it wasn't."""
        with self.lock:
            channel, timer = self.channel, self.timer
            self.timer = self.channel = self.at = None
        if timer is not None:
            timer.cancel()
        return channel


def slash_code(user32):
    """(3.15) The Windows code of the key that types "/", or None when it needs Shift (a German keyboard)."""
    try:
        import ctypes
        user32.GetKeyboardLayout.restype = ctypes.c_void_p
        user32.VkKeyScanExW.restype = ctypes.c_short
        user32.VkKeyScanExW.argtypes = [ctypes.c_wchar, ctypes.c_void_p]
        thread = user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), None)
        got = user32.VkKeyScanExW("/", ctypes.c_void_p(user32.GetKeyboardLayout(thread)))
    except Exception:
        return None
    return got if 0 < got < 0x100 else None


PLAIN_LETTERS = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "...",
                 "\u00a0": " ", "\u00df": "ss", "\u00f8": "o", "\u00d8": "O", "\u00e6": "ae", "\u00c6": "AE", "\u0153": "oe"}


def letter_choices(line):
    """(pure, 3.16) Each letter as it may be typed with real keys: itself, or without its accent when this
    keyboard has no key for it."""
    import unicodedata
    out = []
    for ch in line:
        plain = PLAIN_LETTERS.get(ch) or "".join(c for c in unicodedata.normalize("NFKD", ch) if not unicodedata.combining(c))
        out.append([ch] + ([plain] if plain and plain != ch and plain.isascii() else []))
    return out


def letters_to_type(line, can):
    """(pure, 3.16) The line in letters can(letter) has a key for, or None: it can't be typed (another alphabet)."""
    out = []
    for ways in letter_choices(line):
        got = next((w for w in ways if all(can(c) for c in w)), None)
        if got is None:
            return None
        out.append(got)
    return "".join(out)


def erase_count(line):
    """(pure, 3.13) Backspaces that empty the chat box with this line in it. In gamepad mode WoW's first
    Escape only empties the box and a second one closes it; in the classic chat style the first closes
    it and a second opens the game menu. On an empty box one Escape closes it in both."""
    return len(line) + 4


def newer(latest, mine):
    """(pure) "3.10" is newer than "3.9" (numbers, not letters). Both apps' update checks use it."""
    def parts(v):
        out = []
        for p in str(v or "").lstrip("vV").split("."):
            digits = "".join(ch for ch in p if ch.isdigit())
            out.append(int(digits) if digits else 0)
        return out
    a, b = parts(latest), parts(mine)
    n = max(len(a), len(b))
    return a + [0] * (n - len(a)) > b + [0] * (n - len(b))

WAIT_COST = 2.0  # % errors a second of waiting is worth, for "recommended"


def ranked_engines(lang):
    """(pure) The engines for a language, most accurate first (unmeasured ones last)."""
    measured = RANKING.get(lang, {})
    names = engines_for(lang)
    known = sorted((e for e in names if e in measured), key=lambda e: (measured[e][0], measured[e][1]))
    return known + [e for e in names if e not in measured]


def best_engine(lang):
    """(pure) The recommended engine: accuracy and speed together - every second
    of waiting counts like WAIT_COST more percent of errors (12-16)."""
    measured = RANKING.get(lang, {})
    names = [e for e in engines_for(lang) if e in measured]
    if names:
        return min(names, key=lambda e: measured[e][0] + WAIT_COST * measured[e][1])
    ranked = ranked_engines(lang)
    return ranked[0] if ranked else "tiny.en"


def engine_label(lang, engine):
    """(pure) 'n. Name - 4.1% errors, 0.4 s  (recommended)' for the engine list."""
    measured = RANKING.get(lang, {})
    name = MODELS.get(engine, engine)
    if engine not in measured:
        return "%s  (not measured)" % name
    rank = ranked_engines(lang).index(engine) + 1
    err, wait = measured[engine]
    return "%d. %s - %.1f%% errors, %.1f s%s" % (rank, name, err, wait,
                                              "  \u2605 recommended" if engine == best_engine(lang) else "")


def engines_for(lang):
    """(pure) Engines that can hear this language."""
    if lang == "en":
        return ["tiny.en", "base.en", "small.en", MOONWOW, PARAKEET]
    out = ["small", "medium", "large-v3-turbo"]
    if lang in PARAKEET_LANGS:
        out.insert(0, PARAKEET)
    if lang in CANARY_LANGS:
        out.append("canary")
    if lang == "ru":
        out.append("gigaam")
    if lang in ("ja", "zh"):
        out.append("moonshine-" + lang)
    return out

# (3.10, #cf-voice 12-17: "Language 1 > Language 2 ... live translations!")
# Speak one language, type another. Whisper (small / medium) translates any
# language into English; Canary translates between English and the European
# languages it knows, both ways.
TRANSLATE_WHISPER = ("small", "medium")


def translate_targets(lang):
    """(pure) The languages a line said in `lang` can be typed in (besides itself)."""
    if lang == "en":
        return sorted(CANARY_LANGS - {"en"}, key=lambda c: [k for k, _ in LANGUAGES].index(c))
    return ["en"]


def can_translate(lang, target, engine):
    """(pure) This engine can type `lang` speech as `target`."""
    if not target or target == lang:
        return False
    if engine == "canary":
        return lang in CANARY_LANGS and target in CANARY_LANGS and "en" in (lang, target)
    return target == "en" and lang != "en" and engine in TRANSLATE_WHISPER


def translate_engine(lang, target, chosen=None):
    """(pure) The engine to load to type `lang` as `target` (None: not possible).
    Canary where it can (fast, both ways); else Whisper - the player's own pick
    if it can, else small."""
    if not target or target == lang:
        return None
    if can_translate(lang, target, "canary"):
        return "canary"
    if can_translate(lang, target, chosen):
        return chosen
    if can_translate(lang, target, "small"):
        return "small"
    return None


def engine_to_load(config):
    """(pure) The engine the app loads for these settings (translation picks its own)."""
    lang = config.get("talk_language", "en")
    target = config.get("talk_translate")
    eng = translate_engine(lang, target, config.get("talk_model")) if target else None
    return eng or config.get("talk_model") or best_engine(lang)


def typed_language(config):
    """(pure) The language the words come out in (routing, fixes)."""
    lang = config.get("talk_language", "en")
    target = config.get("talk_translate")
    return target if target and translate_engine(lang, target, config.get("talk_model")) else lang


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
# (12-16) the same, per language: the words players say for each chat (as the game names them)
VOICE_CHANNELS_BY_LANG = {
    "de": {"sagen": "say", "sag": "say", "gruppe": "party", "schlachtzug": "raid", "raid": "raid", "gilde": "guild",
           "instanz": "instance", "schreien": "yell", "schrei": "yell", "antworten": "reply", "antwort": "reply",
           "allgemein": "general", "fl\u00fcstern": "target", "fl\u00fcster": "target"},
    "nl": {"zeg": "say", "zeggen": "say", "groep": "party", "party": "party", "raid": "raid", "gilde": "guild",
           "guild": "guild", "instance": "instance", "instantie": "instance", "schreeuw": "yell", "schreeuwen": "yell",
           "antwoord": "reply", "antwoorden": "reply", "algemeen": "general", "fluister": "target",
           "fluisteren": "target", "whisper": "target"},
    "sv": {"s\u00e4g": "say", "s\u00e4ga": "say", "grupp": "party", "gruppen": "party", "raid": "raid",
           "guild": "guild", "gille": "guild", "gillet": "guild", "instans": "instance", "skrik": "yell", "ropa": "yell",
           "svara": "reply", "svar": "reply", "allm\u00e4n": "general", "viska": "target", "whisper": "target"},
    "fr": {"dire": "say", "groupe": "party", "raid": "raid", "guilde": "guild", "instance": "instance", "crier": "yell",
           "r\u00e9pondre": "reply", "g\u00e9n\u00e9ral": "general", "chuchoter": "target", "murmurer": "target"},
    "es": {"decir": "say", "di": "say", "grupo": "party", "banda": "raid", "raid": "raid", "hermandad": "guild",
           "estancia": "instance", "instancia": "instance", "gritar": "yell", "grita": "yell", "responder": "reply",
           "general": "general", "susurrar": "target", "susurra": "target"},
    "it": {"dire": "say", "di": "say", "gruppo": "party", "incursione": "raid", "raid": "raid", "gilda": "guild",
           "istanza": "instance", "urla": "yell", "urlare": "yell", "rispondi": "reply", "generale": "general",
           "sussurra": "target", "sussurrare": "target"},
    "pt": {"dizer": "say", "diga": "say", "grupo": "party", "raide": "raid", "raid": "raid", "guilda": "guild",
           "inst\u00e2ncia": "instance", "gritar": "yell", "grita": "yell", "responder": "reply", "geral": "general",
           "sussurrar": "target", "sussurra": "target"},
    "ru": {"\u0441\u043a\u0430\u0437\u0430\u0442\u044c": "say", "\u0433\u0440\u0443\u043f\u043f\u0430": "party",
           "\u0433\u0440\u0443\u043f\u043f\u0435": "party", "\u0440\u0435\u0439\u0434": "raid",
           "\u0433\u0438\u043b\u044c\u0434\u0438\u044f": "guild", "\u0433\u0438\u043b\u044c\u0434\u0438\u0438": "guild",
           "\u043a\u0440\u0438\u043a": "yell", "\u043a\u0440\u0438\u043a\u043d\u0443\u0442\u044c": "yell",
           "\u043e\u0442\u0432\u0435\u0442": "reply", "\u043e\u0442\u0432\u0435\u0442\u0438\u0442\u044c": "reply",
           "\u0448\u0435\u043f\u043e\u0442": "target", "\u0448\u0435\u043f\u043d\u0443\u0442\u044c": "target"},
    "zh": {"\u8bf4": "say", "\u961f\u4f0d": "party", "\u5c0f\u961f": "party", "\u56e2\u961f": "raid",
           "\u516c\u4f1a": "guild", "\u526f\u672c": "instance", "\u558a\u8bdd": "yell", "\u56de\u590d": "reply",
           "\u5bc6\u8bed": "target", "\u60c4\u6084\u8bdd": "target"},
    "ko": {"\uc77c\ubc18": "say", "\ud30c\ud2f0": "party", "\uacf5\uaca9\ub300": "raid", "\uae38\ub4dc": "guild",
           "\uc778\uc2a4\ud134\uc2a4": "instance", "\uc678\uce58\uae30": "yell", "\ub2f5\uc7a5": "reply",
           "\uadd3\uc18d\ub9d0": "target"},
    "ja": {"\u30d1\u30fc\u30c6\u30a3\u30fc": "party", "\u30ec\u30a4\u30c9": "raid", "\u30ae\u30eb\u30c9": "guild",
           "\u53eb\u3076": "yell", "\u8fd4\u4fe1": "reply", "\u3055\u3055\u3084\u304d": "target", "\u8a00\u3046": "say"},
}
CANCEL_WORDS_BY_LANG = {
    "de": ("abbrechen", "vergiss es", "egal"),
    "nl": ("annuleren", "annuleer", "laat maar", "vergeet het"),
    "sv": ("avbryt", "gl\u00f6m det", "strunta i det"), "fr": ("annuler", "laisse tomber", "oublie"),
    "es": ("cancelar", "olv\u00eddalo", "da igual"), "it": ("annulla", "lascia perdere", "lascia stare"),
    "pt": ("cancelar", "esquece", "deixa pra l\u00e1"),
    "ru": ("\u043e\u0442\u043c\u0435\u043d\u0430", "\u043e\u0442\u043c\u0435\u043d\u0438\u0442\u044c", "\u0437\u0430\u0431\u0443\u0434\u044c"),
    "zh": ("\u53d6\u6d88", "\u7b97\u4e86"), "ko": ("\ucde8\uc18c", "\ub410\uc5b4"), "ja": ("\u30ad\u30e3\u30f3\u30bb\u30eb", "\u3084\u3081")}


def ends_cancelled(text, words):
    """(pure, 3.13, weakdayz) "Hello everyone, cancel": the last bit, after a pause, is a cancel word.
    Only with a comma or full stop before it: "let's cancel" is a line like any other."""
    import re
    import unicodedata
    bits = []
    for bit in re.split(r"[,.!?;:\u2026\u2014\u2013\u3001\uff0c\u3002\uff01\uff1f\uff1b]+|\s-+\s", unicodedata.normalize("NFC", text or "").lower()):
        bit = " ".join("".join(" " if unicodedata.category(c)[0] in "PS" and c != "'" else c for c in bit).split())
        if bit:
            bits.append(bit)
    return len(bits) > 1 and bits[-1] in words


def route_text(text, channel="default", lang="en"):
    """(pure) The line to put in chat: the button's channel in front, or the
    channel said first ("raid pull in ten"); "whisper Bob hi" -> /w Bob hi;
    a cancel word alone -> None (nothing goes in). Other languages use their
    own channel / cancel words (12-16)."""
    import re
    text = (text or "").strip()
    if not text:
        return None
    if lang and lang != "en":
        return _route_other(text, channel, lang)
    plain = re.sub(r"[^a-z0-9' ]", " ", text.lower())
    plain = " ".join(plain.split())
    if plain in CANCEL_WORDS or ends_cancelled(text, CANCEL_WORDS):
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
ACTS_KEYS = ("lt", "rt", "ltrt", "lb", "rb", "lbrb", "ltlb", "rtrb", "ltrb", "rtlb")  # (cf_mirror.ACTS)
# (3.11) a mark on every key press this app sends, so its own keyboard hook can tell them from
# keys other programs (iCUE...) send for a paddle
OUR_KEYS = 0x43465643  # "CFVC"
F_KEYS = dict((0x70 + i, "F%d" % (i + 1)) for i in range(24))

# (12-16, Italian in #cf-voice: "just let me bind a keyboard button") any
# keyboard key or mouse side button can be a talk button. Not: left / right /
# middle mouse, Escape, the Windows keys, the plain Shift / Ctrl / Alt codes
# (the left / right ones are here).
def _talk_key_names():
    names = dict(F_KEYS)
    for i in range(10):
        names[0x30 + i] = str(i)
        names[0x60 + i] = "Numpad %d" % i
    for i in range(26):
        names[0x41 + i] = chr(0x41 + i)
    names.update({0x05: "Mouse 4", 0x06: "Mouse 5", 0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter",
                  0x13: "Pause", 0x14: "Caps Lock", 0x20: "Space", 0x21: "Page Up", 0x22: "Page Down",
                  0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up", 0x27: "Right", 0x28: "Down",
                  0x2C: "Print Screen", 0x2D: "Insert", 0x2E: "Delete", 0x5D: "Menu key",
                  0x6A: "Numpad *", 0x6B: "Numpad +", 0x6D: "Numpad -", 0x6E: "Numpad .", 0x6F: "Numpad /",
                  0x90: "Num Lock", 0x91: "Scroll Lock", 0xA0: "Left Shift", 0xA1: "Right Shift",
                  0xA2: "Left Ctrl", 0xA3: "Right Ctrl", 0xA4: "Left Alt", 0xA5: "Right Alt",
                  0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/", 0xC0: "`",
                  0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'", 0xE2: "< >"})
    for vk in range(0xA6, 0xB8):
        names.setdefault(vk, "Media key %d" % (vk - 0xA5))
    return names


TALK_KEYS = _talk_key_names()
MOUSE_KEYS = (0x05, 0x06)


def key_name(vk):
    return TALK_KEYS.get(vk, "Key %d" % vk)


def keys_to_pick():
    """(pure, 3.12.2) Every key a talk button can be, for the list: F keys, mouse side buttons, numpad
    first (what a paddle program sends), then the rest by name."""
    first = list(F_KEYS) + list(MOUSE_KEYS) + list(range(0x60, 0x70))
    first = [vk for vk in first if vk in TALK_KEYS]
    return first + sorted((vk for vk in TALK_KEYS if vk not in first), key=lambda vk: (len(TALK_KEYS[vk]) > 1, TALK_KEYS[vk]))


def key_is_spare(vk):
    """(pure) a key that does nothing in WoW or chat by itself: F13 - F24
    and the mouse side buttons. Others still type or do their own job - the
    app keeps them out of the game while they're talk buttons."""
    return 0x7C <= vk <= 0x87 or vk in MOUSE_KEYS


def key_is_paddle_key(vk):
    """(pure, 3.11) a key a paddle program (iCUE, Steam Input...) would send: F keys, the numpad,
    mouse side buttons. Learning a back button takes only these, never letters typed meanwhile
    (owner 12-17: Set Up Paddles picked up "S" and "O")."""
    return vk in F_KEYS or vk in MOUSE_KEYS or 0x60 <= vk <= 0x6F


def key_is_swallowed(vk):
    """(pure) keyboard talk keys the app holds back from the game (so a held
    Numpad 5 doesn't type 55555 in the chat box it opened). F keys are left
    alone: they may also be Controller Forever back buttons."""
    return vk not in F_KEYS and vk not in MOUSE_KEYS



def _route_other(text, channel, lang):
    """(pure) route_text for a language other than English."""
    import unicodedata
    def plain(t):
        t = unicodedata.normalize("NFKC", t).lower()
        return " ".join("".join(" " if unicodedata.category(c)[0] in "PS" else c for c in t).split())
    p = plain(text)
    cancel = CANCEL_WORDS_BY_LANG.get(lang, ())
    if p in cancel or ends_cancelled(text, cancel):
        return None
    words = VOICE_CHANNELS_BY_LANG.get(lang, {})
    nospace = lang in NO_SPACE_LANGS
    for w in sorted(words, key=len, reverse=True):
        if nospace and p.startswith(w) or not nospace and (p == w or p.startswith(w + " ")):
            # (cut the channel word off the original text, keeping its spelling)
            rest = text.strip()
            k = 0
            for idx, ch in enumerate(rest):
                if plain(rest[:idx + 1]).replace(" ", "") == w.replace(" ", ""):
                    k = idx + 1
                    break
            rest = rest[k:].lstrip(" ,.:;\u3001\uff0c\u3002\uff1a").strip()
            if not rest:
                return None
            return CHANNEL_PREFIX.get(words[w], "") + rest[0].upper() + rest[1:]
    return CHANNEL_PREFIX.get(channel, "") + text
def keyboard_talk_keys(config):
    """The keyboard keys (and mouse side buttons) that are talk buttons."""
    return sorted(t["button"] for t in config.get("talks", []) if t.get("guid") == KEYBOARD and isinstance(t["button"], int))


def key_changes(before, now):
    """(downs, ups) between two sets of keys held."""
    return sorted(now - before), sorted(before - now)


# (3.12.4, #cf-voice montholdpickle: the beep was "way loud") how loud the cues are
VOLUMES = [("off", "Off"), ("quiet", "Quiet"), ("normal", "Normal"), ("loud", "Loud")]


def clean_volume(value, sounds=True):
    """(pure) The saved beep volume; settings from before 3.12.4 only had sounds on / off."""
    if value in dict(VOLUMES):
        return value
    return "off" if sounds is False else "normal"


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


def clean_text(text, lang="en"):
    """What the speech model heard, ready to type: one line, no [noise] tags,
    nothing chat would cut (|, the game's colour codes). Other languages keep
    their letters (12-16); English stays plain ASCII as before."""
    import re
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)|\uff08[^\uff09]*\uff09", " ", str(text or ""))
    text = text.replace("|", " ").replace(chr(10), " ").replace(chr(13), " ")
    if lang and lang != "en":
        import unicodedata
        text = unicodedata.normalize("NFC", text)
        text = "".join(ch for ch in text if unicodedata.category(ch)[0] != "C")
        text = re.sub(r"\s+", " ", text).strip()
        data = text.encode("utf-8")[:255]  # (WoW's chat limit is 255 bytes)
        return data.decode("utf-8", "ignore")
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
        # (3.11) a keyboard key back button (iCUE paddle) has no key of its own: it acts as modifiers
        if (isinstance(b, dict) and b.get("guid") == KEYBOARD and isinstance(b.get("button"), int)
                and (b.get("acts") in ACTS_KEYS or b.get("acts") == "")):
            buttons.append({"guid": KEYBOARD, "device": "Keyboard", "button": b["button"], "key": None,
                            "name": str(b.get("name", "")), "acts": b["acts"]})
            continue
        if (isinstance(b, dict) and isinstance(b.get("guid"), str) and isinstance(b.get("button"), int)
                and b.get("key") in KEYS):
            e = {"guid": b["guid"], "device": str(b.get("device", "")), "button": b["button"],
                 "key": b["key"], "name": str(b.get("name", ""))}
            # (3.11) long / double press (each its own key and CF slot), toggle
            for what in ("long", "double"):
                if b.get(what + "_key") in KEYS and isinstance(b.get(what + "_name"), str):
                    e[what + "_key"], e[what + "_name"] = b[what + "_key"], b[what + "_name"]
            if b.get("toggle") is True and "long_key" not in e and "double_key" not in e:
                e["toggle"] = True
            # (3.11) acts as LT / RT / LT + LB ... on the virtual controller
            if b.get("acts") in ACTS_KEYS:
                e["acts"] = b["acts"]
            buttons.append(e)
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
            "talk_volume": clean_volume(data.get("talk_volume"), data.get("talk_sounds")),
            "talk_overlay": data.get("talk_overlay") is not False,
            # (3.11.3) where the words on screen sit; xy = the strip's middle, for "custom" (dragged)
            "talk_spot": data.get("talk_spot") if (data.get("talk_spot") in ("top", "middle") or
                                                   data.get("talk_spot") == "custom" and _clean_xy(data.get("talk_spot_xy"))) else "bottom",
            "talk_spot_xy": _clean_xy(data.get("talk_spot_xy")),
            "talk_open_chat": data.get("talk_open_chat") is not False,
            "talk_send": data.get("talk_send") is True,
            # (3.21, Sivet: the camera stick is dead while WoW's chat stays open) On to start, once for older settings
            # too. talk_close_own = the player switched it on: then also without a "/" key, with a plain Escape.
            "talk_close": data.get("talk_close") is True or "talk_close_own" not in data,
            "talk_close_own": data.get("talk_close_own", data.get("talk_close")) is True,
            "talk_toggle": data.get("talk_toggle") is True,  # (3.20: press once to start, again to stop)
            "talk_model": data.get("talk_model") if data.get("talk_model") in MODELS else "tiny.en",
            "talk_language": data.get("talk_language") if data.get("talk_language") in LANGUAGE_NAME else "en",
            # (10-24: WoW words - the engines learn the game's names and slang,
            # plus the player's own: character, guild, friends)
            "wow_words": data.get("wow_words") is not False,
            "custom_words": _clean_words(data.get("custom_words")),
            "talk_mic": data.get("talk_mic") if isinstance(data.get("talk_mic"), str) else None,
            # (3.10, #cf-voice feedback 12-17) how the words are written, live translation,
            # typing only into WoW
            "talk_style": data.get("talk_style") if data.get("talk_style") in ("normal", "nostop", "casual") else "normal",
            "talk_digits": data.get("talk_digits") is not False,
            "talk_marks": data.get("talk_marks") is not False,  # (3.12.2: "question mark" -> ?)
            "talk_swaps": _clean_swaps(data.get("talk_swaps")),
            "talk_send_commands": data.get("talk_send_commands") is True,  # (3.15: commands go right away)
            "talk_commands": data.get("talk_commands") is not False,  # (3.14: "invite" runs /invite)
            "talk_own_commands": _clean_commands(data.get("talk_own_commands")),
            "talk_translate": data.get("talk_translate") if data.get("talk_translate") in LANGUAGE_NAME else None,
            "talk_wow_only": data.get("talk_wow_only") is True,
            "talk_letters": data.get("talk_letters") is True,  # (3.16: typed with real keys, for a streamed PC)
            # (3.13) mute in Discord while listening, and the key its Push to Mute listens to
            "talk_hush": data.get("talk_hush") is True,
            "talk_hush_key": data.get("talk_hush_key") if data.get("talk_hush_key") in KEYS else None,
            # (12-15: the Back Buttons part is folded away unless shown, or back buttons are set up)
            "show_back_buttons": data["show_back_buttons"] if isinstance(data.get("show_back_buttons"), bool) else bool(buttons),
            # (3.11) two back buttons together, press timing, tray, gyro
            "chords": _clean_chords(data.get("chords")),
            "long_ms": _num(data.get("long_ms"), 150, 2000, 400),
            "double_ms": _num(data.get("double_ms"), 100, 1000, 250),
            "close_to_tray": data.get("close_to_tray") is True,
            "virtual_pad": data.get("virtual_pad") is True,
            "show_gyro": data.get("show_gyro") is True,
            "open_with_wow": data.get("open_with_wow") is True,
            # a push on the controller brings WoW back to the front (cf_return)
            "pad_to_wow": data.get("pad_to_wow") if data.get("pad_to_wow") in ("discord", "browser", "any") else "off",
            # (3.12) Sync my setup: the folder both devices share, and the WoW folder if it was picked by hand
            "sync_on": data.get("sync_on") is True,
            "sync_folder": data.get("sync_folder") if isinstance(data.get("sync_folder"), str) else None,
            "sync_wow": data.get("sync_wow") if isinstance(data.get("sync_wow"), str) else None,
            "ui_page": data.get("ui_page") if data.get("ui_page") in ("voice", "chat", "phone", "back", "gyro", "sync", "app") else "voice",
            "gyro_mode": data.get("gyro_mode") if data.get("gyro_mode") in ("off", "always", "rt", "lt", "button", "toggle") else "off",
            "gyro_button": _clean_gyro_button(data.get("gyro_button")),
            "gyro_speed": _num(data.get("gyro_speed"), 0.5, 100, 16),
            "gyro_center": data.get("gyro_center") is not False,
            "gyro_clamp": data.get("gyro_clamp") is not False,
            "gyro_axis": "roll" if data.get("gyro_axis") == "roll" else "yaw",
            "gyro_invert_x": data.get("gyro_invert_x") is True,
            "gyro_invert_y": data.get("gyro_invert_y") is True,
            "gyro_wow_only": data.get("gyro_wow_only") is not False}


def _num(v, lo, hi, default):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi else default


def _clean_xy(v):
    ok = isinstance(v, list) and len(v) == 2 and all(_num(n, -50000, 50000, None) is not None for n in v)
    return [int(v[0]), int(v[1])] if ok else None


def _clean_chords(chords):
    out = []
    for c in chords if isinstance(chords, list) else []:
        if (isinstance(c, dict) and isinstance(c.get("guid"), str) and c.get("key") in KEYS
                and isinstance(c.get("buttons"), list) and len(c["buttons"]) == 2
                and all(isinstance(x, int) for x in c["buttons"])):
            out.append({"guid": c["guid"], "device": str(c.get("device", "")), "buttons": list(c["buttons"]),
                        "labels": [str(x) for x in (c.get("labels") or [])][:2], "key": c["key"],
                        "name": str(c.get("name", ""))})
    return out


def _clean_gyro_button(b):
    if isinstance(b, dict) and isinstance(b.get("guid"), str) and isinstance(b.get("button"), int):
        return {"guid": b["guid"], "device": str(b.get("device", "")), "button": b["button"], "label": str(b.get("label", ""))}
    return None


def _clean_commands(lines):
    """The player's own voice commands from the settings: ["mount up = /cast Pinto", ...]."""
    import cf_commands
    return ["%s = %s" % (a, b) for a, b in cf_commands.parse_custom(lines if isinstance(lines, list) else [])]


def spoken_command(config, text):
    """(pure, 3.14) What was said as a voice command (cf_commands.find), or None: a chat line."""
    import cf_commands
    if not config.get("talk_commands", True):
        return None
    return cf_commands.find(text, cf_commands.parse_custom(config.get("talk_own_commands") or []), typed_language(config))


def meant(config, text):
    """(pure, 3.15.1) The commands a short line may have been (cf_commands.meant), or None: it is one already,
    commands are off, another language, "cancel", or a channel was said first ("say bags")."""
    import cf_commands
    if (not text or not config.get("talk_commands", True) or typed_language(config) not in (None, "", "en")
            or spoken_command(config, text) or route_text(text) is None
            or cf_commands.plain(text).split()[:1] and cf_commands.plain(text).split()[0] in VOICE_CHANNELS):
        return None
    return cf_commands.meant(text, cf_commands.parse_custom(config.get("talk_own_commands") or []))


def _clean_swaps(swaps):
    """The player's own word swaps from the settings: ["them = dem", ...]."""
    import cf_text
    return ["%s = %s" % (a, b) for a, b in cf_text.parse_swaps(swaps if isinstance(swaps, list) else [])]


WOW_EXE = re.compile(r"^wow(classic)?[a-z]?(-64)?\.exe$")


def is_wow_exe(name):
    """(pure) A running program is the game: Wow.exe, WowClassic.exe, WowT.exe, Wow-64.exe...
    (not WowUp.exe or other tools that start with "wow")."""
    return bool(WOW_EXE.match(os.path.basename(str(name or "")).lower()))


def is_wow_window(exe, title=""):
    """(pure) The window in front is WoW: its program is Wow*.exe (Wow, WowClassic,
    WowB...) or, where the program can't be read, its title is World of Warcraft."""
    name = os.path.basename(str(exe or "")).lower()
    if name:
        return name.startswith("wow") and name.endswith(".exe") or name in ("wow", "wowclassic")
    return str(title or "").strip().lower() == "world of warcraft"


def write_settings(config):
    """(pure) The settings for cf_text.write_line: (style, digits, swaps, language, said marks)."""
    import cf_text
    return (config.get("talk_style", "normal"), config.get("talk_digits", True),
            cf_text.parse_swaps(config.get("talk_swaps") or []), typed_language(config), config.get("talk_marks", True))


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
            inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=OUR_KEYS)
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
                    inp.u.ki = KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags, time=0, dwExtraInfo=OUR_KEYS)
                    items.append(inp)
        if items:
            arr = (INPUT * len(items))(*items)
            sent("typing", len(items), user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))
        if enter_after:
            tap(0x0D, 0x1C)

    def letter_key(ch, layout):
        """(3.16) (key, shift state, dead) that types ch on this keyboard, or None."""
        got = user32.VkKeyScanExW(ch, layout)
        if got == -1 or not 32 <= ord(ch) < 0x10000 or got >> 8 & 0xFF not in (0, 1, 6):  # (6: AltGr)
            return None
        vk, state = got & 0xFF, got >> 8 & 0xFF
        keys = (ctypes.c_ubyte * 256)()
        for bit, code in ((1, 0x10), (2, 0x11), (4, 0x12)):
            keys[code] = 0x80 if state & bit else 0
        buf = ctypes.create_unicode_buffer(8)
        # (4: leaves the keyboard as it is; below 0: a dead key, like ' on a US International one)
        return vk, state, user32.ToUnicodeEx(vk, user32.MapVirtualKeyW(vk, 0), keys, buf, 8, 4, layout) < 0

    def letters(text, enter_after=False, close_after=False):
        """(3.16, bowdy.1337: a streamed PC pasted its own clipboard) Types the line with real key presses, which
        Moonlight and the like pass on. One the keyboard can't type (another alphabet) is pasted."""
        import time
        user32.GetKeyboardLayout.restype = ctypes.c_void_p
        user32.VkKeyScanExW.restype, user32.VkKeyScanExW.argtypes = ctypes.c_short, [ctypes.c_wchar, ctypes.c_void_p]
        user32.ToUnicodeEx.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int,
                                       wintypes.UINT, ctypes.c_void_p]
        thread = user32.GetWindowThreadProcessId(ctypes.c_void_p(user32.GetForegroundWindow()), None)
        layout = ctypes.c_void_p(user32.GetKeyboardLayout(thread))
        line = letters_to_type(text, lambda c: letter_key(c, layout) is not None)
        if line is None:
            note("this keyboard can't type that line: pasted")
            return paste(text, enter_after, close_after)
        caps = user32.GetKeyState(0x14) & 1
        for ch in line:
            vk, state, dead = letter_key(ch, layout)
            if caps and ch.isalpha() and state in (0, 1):
                state ^= 1
            mods = [(0x10, 0)] if state == 1 else [(0xA5, 1)] if state == 6 else []  # (Shift / the right Alt)
            keys = mods + [(vk, 0)]
            items = [(k, x) for k, x in keys] + [(k, x | KEYEVENTF_KEYUP) for k, x in reversed(keys)]
            if dead:
                items += [(0x20, 0), (0x20, KEYEVENTF_KEYUP)]
            arr = (INPUT * len(items))()
            for inp, (k, flags) in zip(arr, items):
                inp.type = 1
                inp.u.ki = KEYBDINPUT(wVk=k, wScan=user32.MapVirtualKeyW(k, 0), dwFlags=flags, time=0, dwExtraInfo=OUR_KEYS)
            sent("letter", len(items), user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))
            time.sleep(0.005)  # (a stream sends them on one by one)
        note("typed %d letters into: %s" % (len(line), foreground()))
        if enter_after:
            time.sleep(0.12)
            tap(0x0D, 0x1C)

    def tap(vk, scan):
        for flags in (0, KEYEVENTF_KEYUP):
            inp = INPUT(type=1)
            inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=OUR_KEYS)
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
            try:
                return letters(*down)
            except Exception as err:
                note("typing the letters failed: %r - pasted" % (err,))
                return paste(*down)
        if key == "ERASE":  # (that many Backspaces in one go)
            items = []
            for flags in (0, KEYEVENTF_KEYUP) * down:
                inp = INPUT(type=1)
                inp.u.ki = KEYBDINPUT(wVk=0x08, wScan=0x0E, dwFlags=flags, time=0, dwExtraInfo=OUR_KEYS)
                items.append(inp)
            arr = (INPUT * len(items))(*items)
            return sent("erase", len(items), user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))
        if key == "ENTER":
            return tap(0x0D, 0x1C)
        if key == "ESCAPE":
            return tap(0x1B, 0x01)
        if key == "SLASH":  # (3.15) the key that types a "/" here; plain on most keyboards, not on all
            at = slash_code(user32)
            return tap(at, user32.MapVirtualKeyW(at, 0)) if at else None
        if key == "PRESS":  # (3.14: a WoW key like SHIFT-B, as cf_commands.split_key gives it)
            import time
            import cf_commands
            mods, name = down
            codes = [{"ALT": 0x12, "CTRL": 0x11, "SHIFT": 0x10}[m] for m in mods] + [cf_commands.NAMED[name][0]]
            far = (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2D, 0x2E, 0x6F)  # (extended keys)
            for vk, up in [(vk, 0) for vk in codes] + [(vk, KEYEVENTF_KEYUP) for vk in reversed(codes)]:
                inp = INPUT(type=1)
                inp.u.ki = KEYBDINPUT(wVk=vk, wScan=user32.MapVirtualKeyW(vk, 0), dwFlags=up | (1 if vk in far else 0),
                                      time=0, dwExtraInfo=OUR_KEYS)
                sent("key %d" % vk, 1, user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)))
                time.sleep(0.03)
            return
        vk, scan = KEYS[key]
        inp = INPUT(type=1)
        inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=0 if down else KEYEVENTF_KEYUP, time=0, dwExtraInfo=OUR_KEYS)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    send.user32, send.kernel32 = user32, kernel32
    return send
