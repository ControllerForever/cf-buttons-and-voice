"""Sync my setup (3.12): the same Controller Forever setup on two PCs (laptop and handheld).

The game syncs its own action bars, but everything Controller Forever saves sits in one file a
PC keeps to itself: _forever_\\WTF\\Account\\<account>\\SavedVariables\\ControllerForever.lua.
This shares that file through a folder both devices have (OneDrive, Dropbox, a network folder).

How it stays safe:
- Only ever changes that file while WoW is closed: the game reads it at login and writes it over on
  the way out, so a swap under a running game would be lost without a word. While WoW runs it only
  reads: what the game wrote at a logout or /reload is sent right away.
- A small note says which device has WoW open, so the other one can warn.
- Every save is a file of its own in the shared folder (never written over), and says which save it
  came from. Two saves from the same one = both devices changed: the player is asked, nothing is guessed.
- A save is only used once it is all there (its fingerprint matches) and looks like a setup file.
- What was here goes into a backup first (the last 30), and Undo or Earlier Setups puts it back. The
  setup a device had before it ever synced is kept for good.
- A setup made with a newer Controller Forever isn't loaded until this device has that version too.
"""
import gzip
import hashlib
import json
import os
import re
import string
import sys
import threading
import time
import uuid

FILE = "ControllerForever.lua"
EXT = ".cfsetup"
KEEP = 10            # saves kept in the shared folder, per account
BACKUPS = 30         # backups kept on this device, per account (and the first one, for good)
FIRST = "before-sync-"
SHELF = "Controller Forever Sync"
NOTE_LIFE = 3 * 86400  # seconds a "WoW is open here" note counts
PATIENCE = 600       # seconds a half-downloaded save is waited for before it is left out
MAX_SIZE = 64 * 1024 * 1024


class Waiting(Exception):
    """A save in the shared folder isn't all here yet."""


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def looks_right(raw):
    """(pure) A whole ControllerForever.lua: only our own variables at the top, every bracket closed."""
    depth, seen = 0, set()
    for line in raw.split(b"\n"):
        s = line.strip()
        if not s:
            continue
        if depth == 0:
            m = re.match(rb"^(ControllerForever\w*) = (\{\}?|nil|true|false|-?[\d.]+|\".*\")$", s)
            if not m:
                return False
            seen.add(m.group(1))
            if m.group(2) == b"{":
                depth = 1
        elif s.startswith(b"}"):
            depth -= 1
        elif s.endswith(b"{"):
            depth += 1
    return depth == 0 and {b"ControllerForeverDB", b"ControllerForeverSlotsDB"} <= seen


def names_in(raw):
    """(pure) The characters in a setup, each once: ["Diail", "Junior", ...]."""
    path, out = [], []
    for line in raw.split(b"\n"):
        s = line.strip()
        if s.startswith(b"}"):
            path = path[:-1]
        elif s.endswith(b"{"):
            path.append(s)
            if len(path) == 3 and path[1].startswith(b'["__chars"]'):
                m = re.match(rb'^\["([^"-]+)-', s)
                name = m and m.group(1).decode("utf-8", "replace")
                if name and name not in out:
                    out.append(name)
    return out


def addon_version(accounts):
    """The Controller Forever version installed next to this account folder ("3.9.75"), or None."""
    toc = os.path.join(os.path.dirname(os.path.dirname(accounts)), "Interface", "AddOns", "ControllerForever",
                       "ControllerForever.toc")
    try:
        with open(toc, encoding="utf-8", errors="replace") as f:
            m = re.search(r"^## Version:\s*(\S+)", f.read(), re.M)
            return m and m.group(1)
    except OSError:
        return None


def older(a, b):
    """(pure) Version a comes before version b. Unknown versions are never older."""
    na, nb = ([int(x) for x in re.findall(r"\d+", str(v or ""))] for v in (a, b))
    return bool(na and nb and na < nb)


def write_whole(path, raw):
    """All of it or nothing: next to the file first, then swapped in."""
    tmp = path + ".cfsync.tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---- where the game is ------------------------------------------------------------------------
def accounts_dir(wow):
    """The WTF\\Account folder of WoW Forever, from the WoW folder or any folder in it, or None."""
    p = os.path.abspath(wow) if wow else ""
    while p:
        for base in (os.path.join(p, "_forever_"), p):
            if os.path.basename(base).lower() == "_forever_":
                d = os.path.join(base, "WTF", "Account")
                if os.path.isdir(d):
                    return d
        up = os.path.dirname(p)
        if up == p:
            return None
        p = up
    return None


def tidy_pick(folder):
    """(pure) Our own folder (or one in it) picked by hand means the one it is in."""
    parts = os.path.normpath(folder).split(os.sep)
    if SHELF in parts:
        parts = parts[:parts.index(SHELF)]
    out = os.sep.join(parts)
    return out + os.sep if out.endswith(":") else out


def my_cloud():
    """("OneDrive", its folder) or ("Dropbox", ...) on this PC, or None. A work OneDrive is never offered."""
    d = os.environ.get("OneDriveConsumer")
    if d and os.path.isdir(d):
        return "OneDrive", os.path.normpath(d)
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("APPDATA")):
        try:
            with open(os.path.join(base or "", "Dropbox", "info.json"), encoding="utf-8") as f:
                d = json.load(f)["personal"]["path"]
            if os.path.isdir(d):
                return "Dropbox", os.path.normpath(d)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return None


def cloud_kind(folder):
    """(pure) What shares this folder, as far as its path tells, or None."""
    p = str(folder or "").lower()
    for word, name in (("onedrive", "OneDrive"), ("dropbox", "Dropbox"), ("google drive", "Google Drive"),
                       ("my drive", "Google Drive"), ("icloud", "iCloud"), ("nextcloud", "Nextcloud"),
                       ("syncthing", "Syncthing")):
        if word in p:
            return name
    return "a network folder" if p.startswith("\\\\") else None


def find_wow():
    """The WoW folder on this PC: Windows' list of programs, then the usual places."""
    tries = []
    if sys.platform == "win32":
        import winreg
        for hive, key in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
            try:
                with winreg.OpenKey(hive, key) as h:
                    for i in range(winreg.QueryInfoKey(h)[0]):
                        name = winreg.EnumKey(h, i)
                        if "warcraft" in name.lower():
                            with winreg.OpenKey(h, name) as k:
                                try:
                                    tries.append(winreg.QueryValueEx(k, "InstallLocation")[0])
                                except OSError:
                                    pass
            except OSError:
                pass
        for letter in string.ascii_uppercase[2:]:
            for sub in ("Program Files (x86)", "Program Files", "", "Games", "Battle.net", "Blizzard"):
                tries.append(os.path.join(letter + ":\\", sub, "World of Warcraft"))
    for t in tries:
        if t and accounts_dir(t):
            return t
    return None


# ---- the shared folder ------------------------------------------------------------------------
def shelf_name(account):
    return re.sub(r"[^A-Za-z0-9_-]", "_", account)


class Shelf:
    """One account's saves in the shared folder."""

    def __init__(self, folder, account, clock=time.time):
        self.dir = os.path.join(folder, SHELF, shelf_name(account))
        self.clock = clock
        self.known = {}   # file name -> head (a save never changes, so it is read once)
        self.late = {}    # file name -> first time it couldn't be read

    def _read(self, name):
        with open(os.path.join(self.dir, name), "rb") as f:
            first = f.readline(65536)
            body = f.read(MAX_SIZE)
        try:
            head = json.loads(first.decode("utf-8"))
            if not (isinstance(head["id"], str) and isinstance(head["parents"], list) and isinstance(head["hash"], str)
                    and isinstance(head["time"], (int, float))):
                raise ValueError("not a save")
            raw = gzip.decompress(body)
        except (ValueError, KeyError, TypeError, EOFError, OSError, UnicodeDecodeError) as err:
            raise Waiting(name) from err
        except Exception as err:  # (zlib.error)
            raise Waiting(name) from err
        if fingerprint(raw) != head["hash"]:
            raise Waiting(name)
        return head, raw

    def saves(self):
        """Every whole save: {id: head}. Raises Waiting while one is still coming in."""
        try:
            names = sorted(n for n in os.listdir(self.dir) if n.endswith(EXT))
        except FileNotFoundError:
            names = []
        out, waiting = {}, None
        for n in names:
            if n not in self.known:
                try:
                    head, _ = self._read(n)
                    head["file"] = n
                    self.known[n] = head
                    self.late.pop(n, None)
                except (Waiting, OSError):
                    if self.clock() - self.late.setdefault(n, self.clock()) < PATIENCE:
                        waiting = n
                    continue
            out[self.known[n]["id"]] = self.known[n]
        if waiting:
            raise Waiting(waiting)
        return out

    @staticmethod
    def newest(saves):
        """(pure) The saves nothing came after, newest first. More than one = made side by side."""
        used = {p for h in saves.values() for p in h["parents"]}
        return sorted((h for h in saves.values() if h["id"] not in used), key=lambda h: (h["time"], h["id"]), reverse=True)

    def setup(self, head):
        return self._read(head["file"])[1]

    def add(self, raw, parents, device, cf=None):
        os.makedirs(self.dir, exist_ok=True)
        now = self.clock()
        head = {"id": uuid.uuid4().hex[:12], "parents": list(parents), "hash": fingerprint(raw), "time": now,
                "device": device, "size": len(raw), "names": names_in(raw)[:40], "cf": cf, "v": 1}
        name = "%s-%s%s" % (time.strftime("%Y%m%d-%H%M%S", time.gmtime(now)), head["id"], EXT)
        write_whole(os.path.join(self.dir, name),
                    json.dumps(head).encode("utf-8") + b"\n" + gzip.compress(raw, 6))
        head["file"] = name
        self.known[name] = head
        self.tidy(head)
        return head

    def tidy(self, head):
        """Old saves go, but only ones the newest save came from."""
        saves = {h["id"]: h for h in self.known.values()}
        line, todo = set(), list(head["parents"])
        while todo:
            i = todo.pop()
            if i in saves and i not in line:
                line.add(i)
                todo += saves[i]["parents"]
        for h in sorted((saves[i] for i in line), key=lambda h: h["time"], reverse=True)[KEEP - 1:]:
            try:
                os.remove(os.path.join(self.dir, h["file"]))
            except FileNotFoundError:
                pass
            except OSError:
                continue
            self.known.pop(h["file"], None)


# ---- this device ------------------------------------------------------------------------------
class Sync:
    """look() does one round for every account and returns {account: (state, detail)}:
    same / sent / got = fine, ask = the player picks (choose), waiting, off, error."""

    def __init__(self, home, device, playing, clock=time.time):
        self.home, self.device, self.playing, self.clock = home, device, playing, clock
        self.lock = threading.Lock()
        self.shelves = {}
        self.path = os.path.join(home, "sync.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.state = json.load(f)
            if not isinstance(self.state.get("accounts"), dict):
                raise ValueError
        except (OSError, ValueError, AttributeError):
            self.state = {"folder": None, "accounts": {}}

    def _save(self):
        os.makedirs(self.home, exist_ok=True)
        write_whole(self.path, json.dumps(self.state, indent=1).encode("utf-8"))

    def _remember(self, account, head, raw):
        self.state["accounts"][account] = {"base": head["id"], "hash": fingerprint(raw), "size": len(raw)}
        self._save()

    def _start(self, folder):
        if self.state.get("folder") != folder:  # (another shared folder: a fresh start)
            self.state = {"folder": folder, "accounts": {}, "me": self.state.get("me")}
            self.shelves = {}

    def _shelf(self, folder, account):
        if account not in self.shelves:
            self.shelves[account] = Shelf(folder, account, self.clock)
        return self.shelves[account]

    @staticmethod
    def file_of(accounts, account):
        return os.path.join(accounts, account, "SavedVariables", FILE)

    @staticmethod
    def accounts_here(accounts):
        return sorted(a for a in os.listdir(accounts)
                      if os.path.isdir(os.path.join(accounts, a, "SavedVariables")) and a != "SavedVariables")

    def _local(self, path):
        try:
            with open(path, "rb") as f:
                return f.read(MAX_SIZE)
        except FileNotFoundError:
            return None

    # -- one round
    def look(self, folder, accounts):
        with self.lock:
            if not os.path.isdir(folder):
                return {"": ("error", "The shared folder isn't there")}
            if not accounts or not os.path.isdir(accounts):
                return {"": ("error", "Can't find WoW Forever's settings folder")}
            if self.playing():
                return {"": ("playing", "")}
            self._start(folder)
            self._note(folder, False)
            out = {}
            for a in self.accounts_here(accounts):
                try:
                    got = self._one(folder, accounts, a)
                except Waiting:
                    got = ("waiting", "")
                except OSError as err:
                    got = ("error", err.strerror or str(err))
                if got:
                    out[a] = got
            return out

    def _one(self, folder, accounts, account):
        path = self.file_of(accounts, account)
        raw = self._local(path)
        self.cf = addon_version(accounts)
        self._keep_first(account, raw)
        shelf = self._shelf(folder, account)
        saves = shelf.saves()
        tops = shelf.newest(saves)
        if not self.state.get("met") and any(h["device"] != self.device for h in saves.values()):
            self.state["met"] = True
        mine = self.state["accounts"].get(account)
        if raw is None and not tops:
            return None  # (an account that never had Controller Forever)
        if raw is not None and not looks_right(raw):
            return ("error", "This device's setup file looks damaged, so it isn't shared")
        here = fingerprint(raw) if raw is not None else None
        if not tops:
            head = shelf.add(raw, [], self.device, self.cf)
            self._remember(account, head, raw)
            return ("sent", head)
        if here in [t["hash"] for t in tops] and len({t["hash"] for t in tops}) == 1:
            if not mine or mine["base"] != tops[0]["id"] or mine["hash"] != here:
                self._remember(account, tops[0], raw)
            return ("same", tops[0])
        if raw is None:
            return self._get(shelf, tops[0], path, None, account) if len(tops) == 1 else ("ask", self._question(tops, mine, None, path))
        if not mine or len(tops) > 1:
            return ("ask", self._question(tops, mine, raw, path))
        changed = here != mine["hash"]
        if tops[0]["id"] == mine["base"]:
            if len(raw) < mine["size"] * 0.4:  # (a wiped setup must not wipe the other device too)
                return ("ask", dict(self._question(tops, None, raw, path), why="small"))
            head = shelf.add(raw, [tops[0]["id"]], self.device, self.cf)
            self._remember(account, head, raw)
            return ("sent", head)
        if changed:
            return ("ask", self._question(tops, mine, raw, path))
        return self._get(shelf, tops[0], path, raw, account)

    def _question(self, tops, mine, raw, path):
        other = next((t for t in tops if not mine or t["id"] != mine["base"]), tops[0])
        here = raw is not None and {"device": self.device, "time": os.path.getmtime(path), "size": len(raw), "names": names_in(raw)}
        return {"why": "first" if not mine else "both", "other": other, "here": here or None}

    def _get(self, shelf, head, path, raw, account):
        if older(self.cf, head.get("cf")):  # (an older addon reading a newer one's file could spoil it)
            return ("old", dict(head, mine=self.cf))
        new = shelf.setup(head)
        if not looks_right(new):
            return ("error", "The other device's setup looks damaged, so it isn't used")
        if raw is not None:
            self._backup(account, raw)
        if self.playing():
            return ("playing", "")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_whole(path, new)
        self._remember(account, head, new)
        return ("got", head)

    def _note(self, folder, on):
        """WoW is open on this device (a small file in the shared folder), or not any more."""
        if not self.state.get("me"):
            self.state["me"] = uuid.uuid4().hex[:8]
            self._save()
        p = os.path.join(folder, SHELF, "open-%s.json" % self.state["me"])
        try:
            if not on:
                if os.path.exists(p):
                    os.remove(p)
            elif not os.path.exists(p):
                os.makedirs(os.path.dirname(p), exist_ok=True)
                write_whole(p, json.dumps({"device": self.device, "time": self.clock()}).encode("utf-8"))
        except OSError:
            pass

    def others(self, folder):
        """The other devices with WoW open, as far as the shared folder knows: [{device, time}]."""
        out, d = [], os.path.join(folder, SHELF)
        try:
            names = [n for n in os.listdir(d) if n.startswith("open-") and n.endswith(".json")]
        except OSError:
            return out
        for n in names:
            if n == "open-%s.json" % self.state.get("me"):
                continue
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    e = json.load(f)
                if isinstance(e["device"], str) and 0 <= self.clock() - e["time"] + 600 < NOTE_LIFE:
                    out.append(e)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return out

    def while_playing(self, folder, accounts):
        """WoW is open: says so in the shared folder, and sends what the game wrote at a logout or
        /reload. Only reads here; anything that needs an answer waits until WoW is closed."""
        sent = []
        with self.lock:
            if self.state.get("folder") != folder or not os.path.isdir(folder) or not accounts:
                return sent
            self._note(folder, True)
            self.cf = addon_version(accounts)
            for a, mine in list(self.state["accounts"].items()):
                try:
                    raw = self._local(self.file_of(accounts, a))
                    if raw is None or fingerprint(raw) == mine["hash"] or len(raw) < mine["size"] * 0.4 or not looks_right(raw):
                        continue
                    shelf = self._shelf(folder, a)
                    tops = shelf.newest(shelf.saves())
                    if [t["id"] for t in tops] == [mine["base"]]:
                        head = shelf.add(raw, [mine["base"]], self.device, self.cf)
                        self._remember(a, head, raw)
                        sent.append(head)
                except (Waiting, OSError):
                    pass
        return sent

    def newer(self, folder, accounts):
        """While WoW runs (only reads): a save from the other device this one hasn't got, or None."""
        with self.lock:
            if self.state.get("folder") != folder:
                return None
            try:
                for a, mine in self.state["accounts"].items():
                    shelf = self._shelf(folder, a)
                    tops = shelf.newest(shelf.saves())
                    if tops and mine["base"] not in [t["id"] for t in tops]:
                        return tops[0]
            except (Waiting, OSError):
                pass
            return None

    # -- the player's answer
    def choose(self, folder, accounts, account, other):
        """other: use the other device's setup here; else this device's goes everywhere."""
        with self.lock:
            if self.playing():
                return ("playing", "")
            self._start(folder)
            path = self.file_of(accounts, account)
            raw = self._local(path)
            self.cf = addon_version(accounts)
            self._keep_first(account, raw)
            shelf = self._shelf(folder, account)
            try:
                tops = shelf.newest(shelf.saves())
                if not tops:
                    return ("error", "The other setup is gone from the shared folder")
                if other:
                    got = self._get(shelf, self._question(tops, self.state["accounts"].get(account), raw, path)["other"],
                                    path, raw, account)
                    if got[0] == "got" and len(tops) > 1:
                        new = self._local(path)
                        self._remember(account, shelf.add(new, [t["id"] for t in tops], self.device, self.cf), new)
                    return got
                if raw is None or not looks_right(raw):
                    return ("error", "This device has no setup to share")
                head = shelf.add(raw, [t["id"] for t in tops], self.device, self.cf)
                self._remember(account, head, raw)
                return ("sent", head)
            except Waiting:
                return ("waiting", "")
            except OSError as err:
                return ("error", err.strerror or str(err))

    # -- backups
    def _shed(self, account):
        return os.path.join(self.home, "sync-backups", shelf_name(account))

    def backups(self, account):
        try:
            return sorted((n for n in os.listdir(self._shed(account)) if n.endswith(".lua") and not n.startswith(FIRST)),
                          reverse=True)
        except FileNotFoundError:
            return []

    def _keep_first(self, account, raw):
        """The setup from before this device ever synced: kept once, never cleared."""
        d = self._shed(account)
        if raw is None or (os.path.isdir(d) and any(n.startswith(FIRST) for n in os.listdir(d))):
            return
        os.makedirs(d, exist_ok=True)
        write_whole(os.path.join(d, FIRST + time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock())) + ".lua"), raw)

    def earlier(self, account):
        """What can be put back, newest first: [{name, time, size, names, first}]."""
        d, out = self._shed(account), []
        try:
            names = sorted(n for n in os.listdir(d) if n.endswith(".lua"))
        except FileNotFoundError:
            return []
        for n in names:
            try:
                t = time.mktime(time.strptime(n.replace(FIRST, "")[:15], "%Y%m%d-%H%M%S"))
                raw = self._local(os.path.join(d, n))
                out.append({"name": n, "time": t, "size": len(raw), "names": names_in(raw), "first": n.startswith(FIRST)})
            except (ValueError, OSError, TypeError):
                pass
        return sorted(out, key=lambda e: (not e["first"], e["name"]), reverse=True)

    def _backup(self, account, raw):
        d = self._shed(account)
        os.makedirs(d, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.clock()))
        n, full = 0, os.path.join(d, name + "-00.lua")
        while os.path.exists(full):
            n += 1
            full = os.path.join(d, "%s-%02d.lua" % (name, n))
        write_whole(full, raw)
        for old in self.backups(account)[BACKUPS:]:
            os.remove(os.path.join(d, old))

    def undo(self, accounts, account):
        """What was here before the last swap comes back (and Undo again swaps it back)."""
        with self.lock:
            if self.playing():
                return ("playing", "")
            names = self.backups(account)
            if not names:
                return ("error", "Nothing to undo")
        return self.put_back(accounts, account, names[0], spend=True)

    def put_back(self, accounts, account, name, spend=False):
        """One earlier setup comes back; the one here now is backed up first."""
        with self.lock:
            if self.playing():
                return ("playing", "")
            try:
                old = os.path.join(self._shed(account), os.path.basename(name))
                raw = self._local(old)
                if raw is None or not looks_right(raw):
                    return ("error", "That earlier setup can't be read")
                path = self.file_of(accounts, account)
                now = self._local(path)
                if now is not None:
                    self._backup(account, now)
                write_whole(path, raw)
                if spend and os.path.exists(old):
                    os.remove(old)
                return ("undone", "")
            except OSError as err:
                return ("error", err.strerror or str(err))


class Watch(threading.Thread):
    """Looks every few seconds; tell(results, did, others with WoW open) and say(what, details) are
    called from this thread. what: "late" = a newer setup came in under a running game, "open" = WoW
    was opened here while another device has it open."""
    EVERY, SETTLE = 10, 4

    def __init__(self, sync, where, tell, say):
        threading.Thread.__init__(self, daemon=True)
        self.sync, self.where, self.tell, self.say = sync, where, tell, say
        self.wake, self.stopping, self.jobs, self.told = threading.Event(), False, [], None
        self.warned = None

    def now(self, job=None):
        """Look right away; job(sync, folder, accounts) runs first (an answer, Undo)."""
        if job:
            self.jobs.append(job)
        self.wake.set()

    def run(self):
        closed_at, was = 0, None
        while not self.stopping:
            wait = 2
            try:
                folder, accounts = self.where()
                if folder:
                    playing = self.sync.playing()
                    if was and not playing:
                        closed_at = time.time()  # (the game has just closed: let it finish writing)
                    was = playing
                    if playing:
                        self.jobs = []
                        others = self.sync.others(folder)
                        if others and self.warned != others[0]["time"]:
                            self.warned = others[0]["time"]
                            self.say("open", others[0])
                        sent = self.sync.while_playing(folder, accounts)
                        self.tell({"": ("playing", sent[0] if sent else "")}, None, others)
                        head = self.sync.newer(folder, accounts)
                        if head and head["id"] != self.told:
                            self.told = head["id"]
                            self.say("late", head)
                        wait = 4
                    elif time.time() - closed_at >= self.SETTLE:
                        did = None
                        while self.jobs:
                            did = self.jobs.pop(0)(self.sync, folder, accounts)
                        self.warned = None
                        self.tell(self.sync.look(folder, accounts), did, self.sync.others(folder))
                        wait = self.EVERY
            except Exception as err:  # (never ends the watch)
                self.tell({"": ("error", "%s: %s" % (type(err).__name__, err))}, None, [])
            self.wake.wait(wait)
            self.wake.clear()


def device_name():
    import platform
    return os.environ.get("COMPUTERNAME") or platform.node() or "this device"


def about(side):
    """(pure) One side of the question: "today 14:05, 840 KB, Diail, Junior"."""
    names = side.get("names") or []
    who = ", ".join(names[:4]) + (" and %d more" % (len(names) - 4) if len(names) > 4 else "")
    return ", ".join(x for x in (when(side["time"]), "%d KB" % max(1, round(side["size"] / 1024)), who) if x)


def nearly_empty(a, b):
    """(pure) a is tiny next to b: most likely a fresh setup nobody wants to keep."""
    return bool(a and b and a["size"] < b["size"] * 0.4)


def short(path, room=58):
    """(pure) A long path keeps its start and its end, so it fits the row."""
    return path if len(path) <= room else path[:14] + "..." + path[-(room - 17):]


def when(t, now=None):
    """(pure) "today 14:05", "yesterday 21:30", "12 Dec 18:00"."""
    now = time.time() if now is None else now
    a, b = time.localtime(t), time.localtime(now)
    clock = time.strftime("%H:%M", a)
    if a[:3] == b[:3]:
        return "today " + clock
    if a[:3] == time.localtime(now - 86400)[:3]:
        return "yesterday " + clock
    return "%d %s" % (a.tm_mday, time.strftime("%b", a)) + " " + clock
