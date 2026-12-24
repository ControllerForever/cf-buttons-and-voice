"""Voice commands (3.14, primalisten / 24ourcity in #cf-voice): "invite", "emote wave", "bags".

Only when it's ALL that was said: "can you invite me" stays a chat line, and "say invite" types the
word. Two kinds of answer:
  ("line", "/invite")                 a chat command, typed like any line (a tap sends it)
  ("window", "OPENALLBAGS", "Bags")   chat closes and WoW's own key for that window is pressed
Windows go by WoW's keys and not by "/run ...": a script typed in chat makes the game count what it
opens as an addon's, and then blocks it in a fight.
No spells and no targeting, on purpose. Shared by the Windows app and the Steam Deck plugin.
"""
import glob
import os
import re

# ---- chat commands: what's said -> what's typed ----
# (no name = your target; /follow and /duel are told so)
LINES = {
    "invite": "/invite", "invite target": "/invite", "send invite": "/invite", "group invite": "/invite",
    "trade": "/trade", "open trade": "/trade", "trade target": "/trade",
    "inspect": "/inspect", "inspect target": "/inspect",
    "follow": "/follow target", "follow target": "/follow target",
    "duel": "/duel target", "dual": "/duel target",  # (what some engines hear)
    "duel target": "/duel target",
    "ready check": "/readycheck", "roll": "/roll", "roll dice": "/roll",
    "dismount": "/dismount", "go afk": "/afk", "go away": "/afk", "do not disturb": "/dnd",
    "time played": "/played", "reload ui": "/reload", "reload interface": "/reload",
}
MARKS = {"star": 1, "circle": 2, "diamond": 3, "triangle": 4, "moon": 5, "square": 6, "cross": 7, "x": 7, "skull": 8}
for _name, _n in MARKS.items():
    LINES["mark " + _name] = "/tm %d" % _n
LINES["clear mark"] = LINES["remove mark"] = "/tm 0"

# ---- emotes: "emote wave" -> /wave ----
EMOTES = set("""agree amaze angry apologize applaud attacktarget bark bashful beckon beg belch bite bleed blink blow
blush boggle bonk bored bounce bow bravo brb burp bye cackle calm cat catty charge cheer chew chicken chuckle clap
cold comfort commend confused congratulate cough cower crack cringe cry cuddle curious curtsey dance ding disappointed
doom drink drool duck eat eye fart fidget flee flex flirt flop followme forthealliance forthehorde frown gasp gaze
giggle glare gloat glower goodbye greet greetings grin groan grovel growl guffaw hail happy healme hello helpme hi
highfive hiss hug hungry impatient incoming insult introduce jk kiss kneel laugh laydown lick listen lol lost love
lavish mad massage mock moo moon mountspecial mourn no nod nosepick oom openfire panic pat peer pest pet pity
pizza point poke ponder pounce praise pray purr raise rasp ready roar rofl rude sad salute scared scratch sexy
shimmy shiver shoo shrug shy sigh sit slap sleep smile smirk snarl snicker sniff snub soothe spit stand
stare surprised surrender talk talkex talkq tap taunt tease thank thirsty threaten tickle tired train veto
victory violin wait wave welcome whine whistle wink work yawn yes""".split())
# how they are said -> the game's word
SAID_EMOTES = {
    "greed": "greet",  # (what every engine hears)
    "thanks": "thank", "thank you": "thank", "sit down": "sit", "stand up": "stand", "lie down": "laydown",
    "lay down": "laydown", "cry out": "cry", "laughing": "laugh", "dancing": "dance", "waving": "wave", "heal": "healme",
    "help": "helpme", "out of mana": "oom", "rolling on the floor": "rofl", "curtsy": "curtsey", "congrats": "congratulate",
    "congratulations": "congratulate", "sorry": "apologize", "apologise": "apologize", "clapping": "clap", "whoa": "amaze",
    "mount special": "mountspecial", "for the horde": "forthehorde", "for the alliance": "forthealliance", "bow down": "bow",
}

# ---- windows: what's said -> WoW's name for the key ----
ONE_BAG = "TOGGLEBACKPACK"  # (when all bags has no key)
BAGS, MAP, HERO, SPELLS, TALENTS = "OPENALLBAGS", "TOGGLEWORLDMAP", "TOGGLECHARACTER0", "TOGGLESPELLBOOK", "TOGGLETALENTS"
QUESTS, FRIENDS, GUILD, SHOT = "TOGGLEQUESTLOG", "TOGGLESOCIAL", "TOGGLEGUILDTAB", "SCREENSHOT"
WINDOW_NAME = {BAGS: "Bags", MAP: "Map", HERO: "Character", SPELLS: "Spellbook", TALENTS: "Talents",
               QUESTS: "Quest log", FRIENDS: "Friends", GUILD: "Guild", SHOT: "Screenshot"}
WINDOWS = {
    "bags": BAGS, "bag": BAGS, "backs": BAGS, "all bags": BAGS, "inventory": BAGS, "backpack": BAGS,
    "map": MAP, "world map": MAP,
    "character": HERO, "character sheet": HERO, "character screen": HERO, "equipment": HERO,
    "spellbook": SPELLS, "spell book": SPELLS, "spells": SPELLS,
    "talents": TALENTS, "talent tree": TALENTS,
    "quest log": QUESTS, "quests": QUESTS, "quest book": QUESTS,
    "friends": FRIENDS, "friends list": FRIENDS, "friend list": FRIENDS, "social": FRIENDS,
    "guild": GUILD, "guild window": GUILD, "guild list": GUILD,
    "screenshot": SHOT, "take a screenshot": SHOT, "take screenshot": SHOT, "screen shot": SHOT,
}
# the game's own keys, for the ones the player never changed (WoW only saves changes)
DEFAULT_KEYS = {BAGS: ["SHIFT-B"], ONE_BAG: ["B", "F12"], MAP: ["M"], HERO: ["C"], SPELLS: ["P"], TALENTS: ["N"], QUESTS: ["L"],
                FRIENDS: ["O"], GUILD: ["J"], SHOT: ["PRINTSCREEN"]}


# what the "What you can say" page shows
HELP = (
    ("With your target", (
        ("Invite \u00b7 Trade \u00b7 Inspect", "Invites, trades with or inspects your target"),
        ("Follow \u00b7 Duel", "Follows or duels your target"),
        ("Mark skull \u00b7 Mark moon...", "Puts that mark on your target. Clear mark takes it off"))),
    ("Group and you", (
        ("Ready check \u00b7 Roll \u00b7 Roll 50", "Starts a ready check, or rolls"),
        ("Go AFK \u00b7 Do not disturb", "Sets your status. Say it again to clear it"),
        ("Dismount \u00b7 Time played \u00b7 Reload UI", "Does just that"))),
    ("Emotes", (
        ("Emote wave \u00b7 Emote dance...", "Any WoW emote: say emote first"),
        ("Emote looks around", "Not a WoW emote? It's written as your own: (your name) looks around"))),
    ("Windows", (
        ("Bags \u00b7 Map \u00b7 Character \u00b7 Spellbook", "Opens or closes it, with the key you have for it in WoW"),
        ("Talents \u00b7 Quest log \u00b7 Friends \u00b7 Guild", "The same. \"Open bags\" works too"),
        ("Screenshot", "Takes one"))),
    ("Good to know", (
        ("Say invite", "Say the chat first and the word is typed instead"),
        ("Lines and windows", "A command waits in chat like any line, or sends by itself if you have that on. Windows open right away"))),
)


def plain(text):
    """(pure) "Ready-check!" -> "ready check"."""
    return " ".join(re.sub(r"[^\w' ]|_", " ", (text or "").lower().replace("\u2019", "'")).split())


def parse_custom(text_or_list):
    """(pure) The player's own: "mount up = /cast Pinto" -> [("mount up", "/cast Pinto")]. Only what
    starts with a / counts; one line each; at most 100."""
    lines = text_or_list if isinstance(text_or_list, list) else str(text_or_list or "").splitlines()
    out = []
    for line in lines:
        said, eq, does = str(line).partition("=")
        said, does = plain(said), " ".join(does.split())
        if eq and said and re.match(r"/\S", does) and len(said) <= 60 and len(does) <= 200:
            out.append((said, does))
    return out[:100]


def bad_lines(text):
    """(pure) The lines parse_custom leaves out, to tell the player."""
    return [t.strip() for t in str(text or "").splitlines() if t.strip() and not parse_custom([t])]


def emote(words):
    """(pure) "wave" -> /wave; "looks around" -> /e looks around (your own words)."""
    words = SAID_EMOTES.get(words, words)
    joined = words.replace(" ", "").replace("'", "")
    return "/" + joined if joined in EMOTES else "/e " + words


def find(text, custom=(), lang="en"):
    """(pure) What was said as a command, or None: then it's a chat line. The built-in ones are English;
    the player's own work in every language."""
    said = plain(text)
    if not said:
        return None
    for words, does in custom:
        if said == words:
            return "line", does
    if lang and lang != "en":
        return None
    if said in LINES:
        return "line", LINES[said]
    m = re.match(r"roll (?:a )?(\d{1,6})$", _digits(said.replace("a hundred", "100")))
    if m:
        return "line", "/roll " + m.group(1)
    m = re.match(r"emo(?:te)?s? (.+)$", said)
    if m:
        return "line", emote(m.group(1))
    window = re.sub(r"^(?:open|close|show)(?: up)? ", "", said)
    window = re.sub(r"^(?:my|the) ", "", window)
    if window in WINDOWS:
        return "window", WINDOWS[window], WINDOW_NAME[WINDOWS[window]]
    return None


def _digits(said):
    import cf_text
    return cf_text.to_digits(said, "en").replace(",", "")


# ---- which key opens it: WoW's own settings ----
NAMED = {  # WoW's name -> (Windows code, X11 name)
    "SPACE": (0x20, "space"), "TAB": (0x09, "Tab"), "BACKSPACE": (0x08, "BackSpace"), "INSERT": (0x2D, "Insert"),
    "DELETE": (0x2E, "Delete"), "HOME": (0x24, "Home"), "END": (0x23, "End"), "PAGEUP": (0x21, "Prior"),
    "PAGEDOWN": (0x22, "Next"), "UP": (0x26, "Up"), "DOWN": (0x28, "Down"), "LEFT": (0x25, "Left"), "RIGHT": (0x27, "Right"),
    "PRINTSCREEN": (0x2C, "Print"), "NUMPADDECIMAL": (0x6E, "KP_Decimal"), "NUMPADPLUS": (0x6B, "KP_Add"),
    "NUMPADMINUS": (0x6D, "KP_Subtract"), "NUMPADMULTIPLY": (0x6A, "KP_Multiply"), "NUMPADDIVIDE": (0x6F, "KP_Divide"),
}
for _i in range(1, 13):
    NAMED["F%d" % _i] = (0x6F + _i, "F%d" % _i)
for _i in range(10):
    NAMED["NUMPAD%d" % _i] = (0x60 + _i, "KP_%d" % _i)
    NAMED[str(_i)] = (0x30 + _i, str(_i))
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    NAMED[_c] = (ord(_c), _c.lower())
MODS = ("ALT", "CTRL", "SHIFT")


def split_key(name):
    """(pure) "CTRL-SHIFT-B" -> (["CTRL", "SHIFT"], "B"); None for one we can't press (mouse, controller...)."""
    parts = str(name or "").upper().split("-")
    mods, key = parts[:-1], parts[-1]
    return (mods, key) if key in NAMED and all(m in MODS for m in mods) else None


def keys_from(text, base=None):
    """(pure) {what: [keys]} after WoW's saved changes ("bind F4 NONE", "bind SHIFT-B OPENALLBAGS")."""
    keys = {what: list(k) for what, k in (base or DEFAULT_KEYS).items()}
    for line in str(text or "").splitlines():
        m = re.match(r"\s*bind\s+(\S+)\s+(.+?)\s*$", line)
        if not m:
            continue
        key, what = m.group(1).upper(), m.group(2).upper()
        for k in keys.values():
            if key in k:
                k.remove(key)
        if what in keys:
            keys[what].insert(0, key)  # (the player's own choice first)
    return keys


def key_for(what, text=""):
    """(pure) The key to press, as split_key gives it, or None: none is set."""
    keys = keys_from(text)
    for name in keys.get(what, []) + (keys[ONE_BAG] if what == BAGS else []):
        got = split_key(name)
        if got:
            return got
    return None


def deck_accounts(home):
    """WoW Forever's WTF/Account on a Steam Deck: in Steam's, Lutris' or Heroic's Windows folder, on the
    Deck or its SD card. The one used last, or None."""
    tail = ("drive_c", "Program Files (x86)", "World of Warcraft", "_forever_", "WTF", "Account")
    found = []
    for start in (os.path.join(home, ".local/share/Steam/steamapps/compatdata/*/pfx"), os.path.join(home, "Games/*"),
                  os.path.join(home, "Games/*/pfx"), os.path.join(home, "Games/Heroic/Prefixes/*"),
                  os.path.join(home, "Games/Heroic/Prefixes/*/*"), os.path.join(home, "Games/Heroic/Prefixes/*/pfx"),
                  "/run/media/*/steamapps/compatdata/*/pfx", "/run/media/*/*/steamapps/compatdata/*/pfx"):
        found += glob.glob(os.path.join(start, *tail))
    def used(d):
        times = [os.path.getmtime(p) for p in glob.glob(os.path.join(glob.escape(d), "*", "SavedVariables"))]
        return max(times) if times else 0
    try:
        return max(found, key=used) if found else None
    except OSError:
        return found[0]


def saved_keys(accounts):
    """The key changes WoW saved: the account's that was played last, and that account's last played
    character's if it has its own. "" when there are none."""
    def newest(paths):
        found = []
        for p in paths:
            try:
                found.append((os.path.getmtime(p), p))
            except OSError:
                pass
        return max(found)[1] if found else None
    if not accounts:
        return ""
    # (SavedVariables is written at every logout; the key files only when a key changes)
    last = newest(d for d in glob.glob(os.path.join(glob.escape(accounts), "*", "SavedVariables")))
    if not last:
        return ""
    account = os.path.dirname(last)
    here = glob.escape(account)
    hero = newest(d for d in glob.glob(os.path.join(here, "*", "*", "SavedVariables")))
    for folder in ([os.path.dirname(hero)] if hero else []) + [account]:
        try:
            with open(os.path.join(folder, "bindings-cache.wtf"), encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            pass
    return ""
