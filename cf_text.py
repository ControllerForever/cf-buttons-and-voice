"""How a heard line is written (3.10, from #cf-voice feedback 12-17): numbers
as digits, the player's own word swaps, and the text style (Normal / No full
stops / Casual = lowercase, no punctuation). Also: a line that came out in the
wrong script (Russian heard as English) is caught here.

All pure: no device, no window. Shared by the Windows app and the Steam Deck
plugin.
"""
import re
import unicodedata

STYLES = [("normal", "Normal", "Capitals and punctuation, as heard"),
          ("nostop", "No full stops", "Drops the full stop at the end"),
          ("casual", "Casual", "all lowercase, no punctuation")]
STYLE_NAME = {k: n for k, n, _ in STYLES}

# ---- numbers as digits ------------------------------------------------------
_EN_SMALL = {"zero": 0, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
             "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_EN_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_EN_BIG = {"hundred": 100, "thousand": 1000}
# Other languages: single words only (the word for "one" is left alone - it is
# also "a" / "an" in most of them; so are words that mean something else too).
_OTHER = {
    "de": "null zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn "
          "siebzehn achtzehn neunzehn zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig hundert",
    "nl": "nul twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien "
          "zeventien achttien negentien twintig dertig veertig vijftig zestig zeventig tachtig negentig honderd",
    "sv": "noll två tre fyra fem sex sju åtta nio tio elva tolv tretton fjorton femton sexton sjutton arton "
          "nitton tjugo trettio fyrtio femtio sextio sjuttio åttio nittio hundra",
    "fr": "zéro deux trois quatre cinq six sept huit - dix onze douze treize quatorze quinze seize dix-sept "
          "dix-huit dix-neuf vingt trente quarante cinquante soixante soixante-dix quatre-vingts quatre-vingt-dix cent",
    "es": "cero dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis "
          "diecisiete dieciocho diecinueve veinte treinta cuarenta cincuenta sesenta setenta ochenta noventa cien",
    "it": "zero due tre quattro cinque sei sette - nove dieci undici dodici tredici quattordici quindici sedici "
          "diciassette diciotto diciannove venti trenta quaranta cinquanta sessanta settanta ottanta novanta cento",
    "pt": "zero dois três quatro cinco seis sete oito nove dez onze doze treze catorze quinze dezesseis "
          "dezessete dezoito dezenove vinte trinta quarenta cinquenta sessenta setenta oitenta noventa cem",
}
_VALUES = [0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 30, 40, 50, 60, 70, 80, 90, 100]
OTHER_NUMBERS = {lang: {w: v for w, v in zip(words.split(), _VALUES) if w != "-"} for lang, words in _OTHER.items()}

_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)


def _en_number(words):
    """(pure) The longest number at the start of words -> (value, words used) or (None, 0).
    "twenty five" -> 25; "one hundred" -> 100; a lone "one" isn't one."""
    total, current, used, last = 0, 0, 0, None
    for i, raw in enumerate(words):
        w = raw.lower()
        if w == "and" and last in ("big",) and i + 1 < len(words):
            continue
        if w in _EN_SMALL or (w == "one" and (i + 1 < len(words) and words[i + 1].lower() in _EN_BIG)):
            if last in ("small", "one"):
                break
            current += 1 if w == "one" else _EN_SMALL[w]
            last, used = "small", i + 1
        elif w in _EN_TENS:
            if last in ("small", "tens"):
                break
            current += _EN_TENS[w]
            last, used = "tens", i + 1
        elif w in _EN_BIG and last in ("small", "tens"):
            if w == "hundred":
                current *= 100
            else:
                total, current = total + current * 1000, 0
            last, used = "big", i + 1
        elif w == "one" and last == "tens":
            current += 1
            last, used = "small", i + 1
        else:
            break
    if not used:
        return None, 0
    return total + current, used


def to_digits(text, lang="en"):
    """(pure) Number words -> digits: "pull in ten" -> "pull in 10", "twenty five
    gold" -> "25 gold". "one" alone stays (that one, no one)."""
    if not text:
        return text
    if lang == "en":
        tokens = re.split(r"(\s+)", text)
        words = [(i, t) for i, t in enumerate(tokens) if t and not t.isspace()]
        out_map, k = {}, 0
        while k < len(words):
            bare = [re.sub(r"^\W+|\W+$", "", t) for _, t in words[k:k + 8]]
            value, used = _en_number(bare)
            if value is not None and used:
                first_i, first_t = words[k]
                last_i, last_t = words[k + used - 1]
                lead = re.match(r"^\W*", first_t).group(0)
                trail = re.search(r"\W*$", last_t).group(0)
                out_map[first_i] = lead + str(value) + trail
                for j in range(k + 1, k + used):
                    out_map[words[j][0]] = None
                k += used
            else:
                k += 1
        pieces = []
        for i, t in enumerate(tokens):
            if i in out_map:
                if out_map[i] is None:
                    if pieces and pieces[-1].isspace():
                        pieces.pop()
                    continue
                pieces.append(out_map[i])
            else:
                pieces.append(t)
        return "".join(pieces)
    table = OTHER_NUMBERS.get(lang)
    if not table:
        return text

    def swap(m):
        v = table.get(m.group(0).lower())
        return str(v) if v is not None else m.group(0)
    return _WORD.sub(swap, text)


# ---- the player's own swaps (the "trollerizer": them -> dem) ----------------
def parse_swaps(text_or_list):
    """(pure) Lines "them = dem" (or "them -> dem") -> [("them", "dem")]. Blank /
    broken lines are skipped; at most 200."""
    lines = text_or_list if isinstance(text_or_list, list) else str(text_or_list or "").splitlines()
    out = []
    for line in lines:
        if isinstance(line, (list, tuple)) and len(line) == 2:
            a, b = str(line[0]), str(line[1])
        else:
            parts = re.split(r"\s*(?:->|=>|=|→)\s*", str(line).strip(), maxsplit=1)
            if len(parts) != 2:
                continue
            a, b = parts
        a, b = " ".join(a.split()), " ".join(b.split())
        if a and len(a) <= 60 and len(b) <= 60:
            out.append((a, b))
    return out[:200]


def apply_swaps(text, swaps):
    """(pure) Whole words / phrases swapped, any case; a capital first letter is
    kept. Longer phrases go first ("are you" before "you")."""
    for a, b in sorted(swaps or (), key=lambda s: -len(s[0])):
        pat = re.compile(r"(?<![\w'])" + re.escape(a) + r"(?![\w'])", re.IGNORECASE | re.UNICODE)

        def rep(m, b=b):
            got = m.group(0)
            if b and got[:1].isupper() and not got.isupper():
                return b[:1].upper() + b[1:]
            return b
        text = pat.sub(rep, text)
    return " ".join(text.split())


# ---- spoken punctuation (3.12.2, veldi420 in #cf-voice) ----------------------
# Said marks stand as private characters until the style is done: Casual and No full stops
# take out what the engine put in, never a mark the player asked for.
_SAID = {"question mark": "\ue001", "exclamation mark": "\ue002", "exclamation point": "\ue002", "comma": "\ue003"}
_MARK = {"\ue001": "?", "\ue002": "!", "\ue003": ","}
_SAID_RE = re.compile(r"(?P<before>(?:\b(?:a|an|the|my|your|big)\s+)?)"
                      r"[\s,.!?;:]*\b(?P<what>question[\s-]+mark|exclamation[\s-]+(?:mark|point)|comma)\b(?P<after>[,.!?;:]*)\s*",
                      re.IGNORECASE)


def say_marks(text):
    """(pure, English) "are you ready question mark" -> "are you ready?" with the mark as a private
    character (see _MARK). "a question mark" / "the comma" are about the word: left alone."""
    def put(m):
        if m.group("before"):
            return m.group(0)
        said = _SAID[" ".join(re.split(r"[\s-]+", m.group("what").lower()))]
        # (Fast WoW writes some said marks itself: "what question mark exclamation mark" -> "What question mark!")
        return said + ("\ue002" if said == "\ue001" and "!" in m.group("after") else "") + " "
    text = re.sub(r"(?<=\w)\s+([?!,])", r"\1", _SAID_RE.sub(put, text or ""))  # ("summon me ?")
    text = re.sub("([\ue001-\ue003]) (?=[\ue001-\ue003])", r"\1", text)  # ("??", "?!")
    return re.sub("([\ue001\ue002] )(\\w)", lambda m: m.group(1) + m.group(2).upper(), text).strip()


def show_marks(text):
    for k, v in _MARK.items():
        text = text.replace(k, v)
    return text


# ---- style ------------------------------------------------------------------
_END = ".。．"
_PUNCT = set(".,!?;:…\"“”«»¡¿。、，！？：；")


def style(text, how="normal"):
    """(pure) normal: as is. nostop: no full stop at the end. casual: lowercase,
    no punctuation (a dot or colon between digits stays: 2.5, 10:30)."""
    if not text or how == "normal":
        return text
    if how == "nostop":
        t = text.rstrip()
        while t and t[-1] in _END and not t.endswith(".."):
            t = t[:-1].rstrip()
        return t
    out = []
    for i, ch in enumerate(text):
        if ch in _PUNCT:
            prev = text[i - 1] if i else ""
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if ch in ".:" and prev.isdigit() and nxt.isdigit():
                out.append(ch)
            else:
                out.append(" ")
        else:
            out.append(ch)
    return " ".join("".join(out).lower().split())


def split_prefix(line):
    """(pure) "/p hello" -> ("/p ", "hello"); a line without a chat command -> ("", line)."""
    m = re.match(r"^(/\S+\s+)(.*)$", line or "", re.S)
    return (m.group(1), m.group(2)) if m else ("", line or "")


def write_line(line, how="normal", digits=True, swaps=(), lang="en", marks=False):
    """(pure) The routed line as the player wants it written: the chat command in
    front is left alone; the words get said marks, digits, swaps, then the style."""
    prefix, words = split_prefix(line)
    if marks and lang == "en":
        words = say_marks(words)
    if digits:
        words = to_digits(words, lang)
    if swaps:
        words = apply_swaps(words, swaps)
    words = style(words, how)
    if not words.strip():
        return None
    return prefix + show_marks(words)


# ---- the language it came out in --------------------------------------------
_SCRIPTS = {"ru": ("CYRILLIC",), "zh": ("CJK",), "ja": ("CJK", "HIRAGANA", "KATAKANA"), "ko": ("HANGUL",)}


def wrong_script(text, lang):
    """(pure) For a language with its own script: the line came out mostly in
    Latin letters (Russian heard as English) -> True."""
    want = _SCRIPTS.get(lang)
    if not want or not text:
        return False
    mine = latin = 0
    for ch in text:
        if not ch.isalpha():
            continue
        name = unicodedata.name(ch, "")
        if any(name.startswith(s) for s in want):
            mine += 1
        elif name.startswith("LATIN"):
            latin += 1
    # (WoW names in Latin inside a Russian line are fine: only mostly-Latin counts)
    return latin >= 4 and latin > 2 * mine
