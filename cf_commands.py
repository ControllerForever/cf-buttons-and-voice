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
# (3.15, weakdayz: "mark skull" came back as mark of skull, mark's skull, mark's goal, skull mark)
# (3.15.1, Diail: "skull" by itself. The engines' mishearings, from his heard.log and from rough test clips)
MARK_ALONE = {"skulls": "skull", "scull": "skull", "skol": "skull", "sko": "skull", "sculpt": "skull", "sculp": "skull",
              "scalp": "skull", "skoal": "skull", "skoll": "skull", "skulk": "skull", "stars": "star", "starry": "star",
              "starf": "star", "circles": "circle", "diamonds": "diamond", "triangles": "triangle", "dry angle": "triangle",
              "try angle": "triangle", "squares": "square", "squared": "square", "moons": "moon"}
# (these are also real chat, so only after "mark")
MARK_HEARD = dict(MARK_ALONE, goal="skull", school="skull", score="skull", man="moon", men="moon", start="star",
                  scarf="star", axe="x", ex="x")
for _name in list(MARKS) + list(MARK_ALONE):
    LINES[_name] = "/tm %d" % MARKS[MARK_ALONE.get(_name, _name)]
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
    "neil": "kneel", "grown": "groan", "stair": "stare", "yon": "yawn",
    "thanks": "thank", "thank you": "thank", "sit down": "sit", "stand up": "stand", "lie down": "laydown",
    "lay down": "laydown", "cry out": "cry", "laughing": "laugh", "dancing": "dance", "waving": "wave", "heal": "healme",
    "help": "helpme", "out of mana": "oom", "rolling on the floor": "rofl", "curtsy": "curtsey", "congrats": "congratulate",
    "congratulations": "congratulate", "sorry": "apologize", "apologise": "apologize", "clapping": "clap", "whoa": "amaze",
    "mount special": "mountspecial", "for the horde": "forthehorde", "for the alliance": "forthealliance", "bow down": "bow",
}

# These work without "emote" in front. Only clear actions: what players also say as a chat line by
# itself (no, ready, thanks, drink, wait, moon...) still needs it.
BARE_EMOTES = set("""applaud bark blush bow burp cackle cheer chicken chuckle clap cower cringe cry curtsey dance drool
fart flex flirt frown gasp giggle glare gloat grin groan growl highfive hug kiss kneel laugh lick moo nod pat poke purr roar
salute shimmy shiver shrug sigh sit slap smile smirk snarl snicker sniff spit stare tickle wave whistle wink yawn""".split())

# ---- windows: what's said -> WoW's name for the key ----
ONE_BAG = "TOGGLEBACKPACK"  # (when all bags has no key)
BAGS, MAP, HERO, SPELLS, TALENTS = "OPENALLBAGS", "TOGGLEWORLDMAP", "TOGGLECHARACTER0", "TOGGLESPELLBOOK", "TOGGLETALENTS"
QUESTS, FRIENDS, GUILD, SHOT = "TOGGLEQUESTLOG", "TOGGLESOCIAL", "TOGGLEGUILDTAB", "SCREENSHOT"
SLASH = "OPENCHATSLASH"  # (3.15: WoW's key that opens chat with a "/" in it)
CLOSE = "TOGGLEGAMEMENU"  # (Escape: WoW closes every window with one press)
CF_SPELLS = "CFSPELLBOOK"  # (Controller Forever's own; the game's when the addon isn't there)
WINDOW_NAME = {BAGS: "Bags", MAP: "Map", HERO: "Character", SPELLS: "Spellbook", TALENTS: "Talents",
               QUESTS: "Quest log", FRIENDS: "Friends", GUILD: "Guild", SHOT: "Screenshot",
               CLOSE: "Close all", CF_SPELLS: "Spellbook"}
WINDOWS = {
    "bags": BAGS, "bag": BAGS, "backs": BAGS, "all bags": BAGS, "inventory": BAGS, "backpack": BAGS,
    "map": MAP, "world map": MAP,
    "character": HERO, "character sheet": HERO, "character screen": HERO, "equipment": HERO,
    "spellbook": CF_SPELLS, "spell book": CF_SPELLS, "spells": CF_SPELLS, "cf spellbook": CF_SPELLS, "controller forever spellbook": CF_SPELLS,
    "blizzard spellbook": SPELLS, "blizzard's spellbook": SPELLS, "blizzard spell book": SPELLS, "wow spellbook": SPELLS,
    "wow spell book": SPELLS, "game spellbook": SPELLS,
    "close all": CLOSE, "close it all": CLOSE, "close everything": CLOSE, "close all windows": CLOSE, "close windows": CLOSE,
    "close the windows": CLOSE, "close window": CLOSE, "close the window": CLOSE,
    "talents": TALENTS, "talent tree": TALENTS,
    "quest log": QUESTS, "quest vlog": QUESTS, "quests": QUESTS, "quest book": QUESTS,
    "friends": FRIENDS, "friends list": FRIENDS, "friend list": FRIENDS, "social": FRIENDS,
    "guild": GUILD, "guild window": GUILD, "guild list": GUILD,
    "screenshot": SHOT, "take a screenshot": SHOT, "take screenshot": SHOT, "screen shot": SHOT,
}
# the game's own keys, for the ones the player never changed (WoW only saves changes)
DEFAULT_KEYS = {BAGS: ["SHIFT-B"], ONE_BAG: ["B", "F12"], MAP: ["M"], HERO: ["C"], SPELLS: ["P"], TALENTS: ["N"], QUESTS: ["L"],
                FRIENDS: ["O"], GUILD: ["J"], SHOT: ["PRINTSCREEN"], CLOSE: ["ESCAPE"], SLASH: ["/"]}


# what the "What you can say" page shows
HELP = (
    ("With your target", (
        ("Invite \u00b7 Trade \u00b7 Inspect", "Invites, trades with or inspects your target"),
        ("Follow \u00b7 Duel", "Follows or duels your target"),
        ("Skull \u00b7 Cross \u00b7 Moon \u00b7 Star...", "Puts that mark on your target (\"mark skull\" works too). Clear mark takes it off"))),
    ("Group and you", (
        ("Ready check \u00b7 Roll \u00b7 Roll 50", "Starts a ready check, or rolls"),
        ("Go AFK \u00b7 Do not disturb", "Sets your status. Say it again to clear it"),
        ("Dismount \u00b7 Time played \u00b7 Reload UI", "Does just that"))),
    ("Emotes", (
        ("Wave \u00b7 Dance \u00b7 Bow \u00b7 Laugh...", "Clear actions work by themselves"),
        ("Emote ready \u00b7 Emote thanks...", "Any WoW emote, also the words you'd normally type"),
        ("Emote looks around", "Not a WoW emote? It's written as your own: (your name) looks around"))),
    ("Windows", (
        ("Bags \u00b7 Map \u00b7 Character", "Opens or closes it, with the key you have for it in WoW"),
        ("Talents \u00b7 Quest log \u00b7 Friends \u00b7 Guild", "The same. \"Open bags\" works too"),
        ("Spellbook", "Controller Forever's own, if you have the addon. \"Blizzard spellbook\" opens WoW's"),
        ("Close all", "Closes every open window, as Escape does: Controller Forever's menu goes back a step, and with nothing open you get the game menu"),
        ("Screenshot", "Takes one"))),
    ("Good to know", (
        ("Say invite", "Say the chat first and the word is typed instead"),
        ("Lines and windows", "A command waits in chat like any line, or goes right away with Send commands right away on. Windows open right away"))),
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
    words = said.split()
    once = words[0] if len(set(words)) == 1 else said  # (a very short clip: an engine can say it over and over)
    for want in (said, once):
        for own, does in custom:
            if want == own:
                return "line", does
    said = once
    if lang and lang != "en":
        return None
    if said in LINES:
        return "line", LINES[said]
    m = (re.match(r"(?:mark|marks|mark's|marked|marc)(?: (?:of|a|the|as|with))? (\w+)$", said)
         or re.match(r"(\w+) (?:mark|marks|marc)$", said))
    mark = m and MARKS.get(MARK_HEARD.get(m.group(1), m.group(1)))
    if not mark:  # (3.15.1: "mark" in a low voice; only before a mark's own name: "smart man" is chat)
        m = re.match(r"(?:arc|park|bark|lark|hard|ward|fork|smart) (\w+)$", said)
        mark = m and MARKS.get(m.group(1))
    if mark:
        return "line", "/tm %d" % mark
    m = re.match(r"roll (?:a )?(\d{1,6})$", _digits(said.replace("a hundred", "100")))
    if m:
        return "line", "/roll " + m.group(1)
    m = re.match(r"emo(?:te)?s? (.+)$", said)
    if m:
        return "line", emote(m.group(1))
    line = emote(said)
    if line[1:] in BARE_EMOTES:  # (3.14: just "wave")
        return "line", line
    window = said
    if said not in WINDOWS:
        window = re.sub(r"^(?:open|close|show)(?: up)? ", "", said)
        window = re.sub(r"^(?:my|the) ", "", window)
    if window in WINDOWS:
        return "window", WINDOWS[window], WINDOW_NAME[WINDOWS[window]]
    return None


# what the engine is asked about a short line (3.15.1 the marks, 3.15.2 every command)
ASKED = ("bags", "open bags", "map", "character", "spellbook", "close all", "talents", "quest log", "friends", "guild",
         "screenshot", "invite", "trade", "inspect", "follow", "duel", "ready check", "roll", "dismount", "go AFK",
         "do not disturb", "time played", "reload UI", "clear mark")


def meant(text, custom=()):
    """(pure) A short line that is no command by its words: ({what: (ways to say it)}, {what: how much worse
    than the words heard it may fit the sound}). What = the words find() knows.
    Measured 12-24 with two voices, normal and low: 82 commands and the marks against 219 things players
    say in chat. Every command but the emotes was found; emotes sound like too many words (hat / pat,
    late / wave), so they must fit nearly as well. Real chat of two words is 5 or more away, of three or more
    words 9; a real "let's go" is 15 from every mark ("skull" heard as "Let's go": 3 to 9)."""
    said = plain(text)
    words = len(set(said.split()))
    some = 8.0 if words > 2 else 4.8 if words == 2 else 0.0
    mark = 12.0 if said == "mark" else 10.0 if said in ("let's go", "lets go") or said.startswith("mark") else 3.4
    ways, within = {}, {}
    for phrases, limit in ((ASKED[:11], 3.4), (ASKED[11:], 2.4), (sorted(BARE_EMOTES), 1.5), ([own for own, _ in custom], 2.4)):
        for phrase in phrases:
            ways[phrase], within[phrase] = (phrase[:1].upper() + phrase[1:] + ".",), max(limit, some)
    for name in MARKS:
        ways[name], within[name] = (name.capitalize() + ".", "Mark " + name + "."), max(mark, some)
    ways["bags"] += ways.pop("open bags")
    return ways, within


def _digits(said):
    import cf_text
    return cf_text.to_digits(said, "en").replace(",", "")


# ---- which key opens it: WoW's own settings ----
NAMED = {  # WoW's name -> (Windows code, X11 name)
    "ESCAPE": (0x1B, "Escape"), "SPACE": (0x20, "space"), "TAB": (0x09, "Tab"), "BACKSPACE": (0x08, "BackSpace"), "INSERT": (0x2D, "Insert"),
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
    what = SPELLS if what == CF_SPELLS else what
    keys = keys_from(text)
    for name in keys.get(what, []) + (keys[ONE_BAG] if what == BAGS else []):
        got = split_key(name)
        if got:
            return got
    return None


def slash_key(text=""):
    """(pure, 3.15) WoW opens chat with its own "/" key. With chat already open the same key only types a /,
    so "/" and a Backspace always end with chat open."""
    return "/" in keys_from(text)[SLASH]


def addon_line(what, accounts):
    """The chat line that opens Controller Forever's own window, or None: WoW's key does it.
    accounts = WTF/Account; the addon sits beside it in Interface/AddOns."""
    if what != CF_SPELLS or not accounts:
        return None
    addon = os.path.join(accounts, "..", "..", "Interface", "AddOns", "ControllerForever")
    return "/cr spellbook" if os.path.isdir(addon) else None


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
