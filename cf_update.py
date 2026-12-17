"""Windows app updates (3.11, owner 12-17: "Can people auto update with windows version?").

check()    asks GitHub for the newest release; a newer one gives {"latest", "url", "size", "page"}.
download() fetches the new exe next to ours as <exe>.new and checks it is whole.
swap()     Windows lets a running exe be renamed: ours becomes <exe>.old, the new one takes its
           name, and it is started with --wait-pid so it opens once this one has closed.
tidy()     at start: removes a leftover <exe>.old / <exe>.new.

Only the built exe updates itself; run from source it only points at the release page."""
import json
import os
import subprocess
import sys
import time
import urllib.request

import cf_backbuttons_core as core

# (CF_VOICE_UPDATE_API / CF_VOICE_UPDATE_AUTO: test switches only - a local fake release, no click)
API = os.environ.get("CF_VOICE_UPDATE_API") or "https://api.github.com/repos/ControllerForever/cf-buttons-and-voice/releases/latest"
AUTO = bool(os.environ.get("CF_VOICE_UPDATE_AUTO"))
PAGE = "https://github.com/ControllerForever/cf-buttons-and-voice/releases/latest"
EXE_NAME = "CFButtonsAndVoice.exe"
AGENT = "cf-voice-windows"


def newer(latest, mine):
    """(pure) "3.10" is newer than "3.9" (numbers, not letters)."""
    return core.newer(latest, mine)


def pick(release, mine):
    """(pure) The update in a GitHub release answer, or None when it isn't newer / has no exe."""
    tag = str((release or {}).get("tag_name") or "")
    if not tag or not newer(tag, mine):
        return None
    for a in release.get("assets") or []:
        if a.get("name") == EXE_NAME and a.get("browser_download_url"):
            return {"latest": tag.lstrip("vV"), "url": a["browser_download_url"], "size": int(a.get("size") or 0),
                    "page": release.get("html_url") or PAGE}
    return None


def check(timeout=10):
    req = urllib.request.Request(API, headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return pick(json.loads(r.read().decode("utf-8")), core.VERSION)


def own_exe():
    """Our exe when we are the built app, else None (run from source)."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return None


def can_self_update():
    exe = own_exe()
    return bool(exe) and os.access(os.path.dirname(exe), os.W_OK)


def download(update, exe, progress=None):
    """Fetches the new exe to <exe>.new; returns its path. Raises if it isn't whole."""
    new = exe + ".new"
    req = urllib.request.Request(update["url"], headers={"User-Agent": AGENT})
    got = 0
    with urllib.request.urlopen(req, timeout=30) as r, open(new, "wb") as f:
        total = update.get("size") or int(r.headers.get("Content-Length") or 0)
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
            got += len(block)
            if progress and total:
                progress(got / total)
    ok, why = whole(new, update.get("size"))
    if not ok:
        try:
            os.remove(new)
        except OSError:
            pass
        raise IOError(why)
    return new


def whole(path, size):
    """(pure-ish) The download is a Windows program of the size GitHub gave."""
    try:
        have = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(2)
    except OSError as err:
        return False, str(err)
    if size and have != size:
        return False, "download cut short (%d of %d bytes)" % (have, size)
    if head != b"MZ":
        return False, "download is not a Windows program"
    return True, ""


def swap(exe, new):
    """Ours -> <exe>.old, the new one -> <exe>, then starts it (it waits for us to close)."""
    old = exe + ".old"
    if os.path.exists(old):
        os.remove(old)  # (a leftover from the last update; not running any more)
    os.replace(exe, old)
    try:
        os.replace(new, exe)
    except OSError:
        os.replace(old, exe)  # (put ours back: never leave no exe)
        raise
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CF_VOICE_UPDATE_")}
    # (a frozen app starting itself hands on its own unpack folder; PyInstaller 6.9+ starts fresh with this)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([exe, "--wait-pid", str(os.getpid())], cwd=os.path.dirname(exe), creationflags=flags,
                     close_fds=True, env=env)


def wait_for(pid, limit=30.0):
    """--wait-pid: the old copy is closing; start only once it's gone (at most `limit` s)."""
    end = time.time() + limit
    while time.time() < end and alive(pid):
        time.sleep(0.2)


def alive(pid):
    if sys.platform != "win32":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if not h:
        return False
    try:
        return k.WaitForSingleObject(h, 0) == 0x102  # WAIT_TIMEOUT = still running
    finally:
        k.CloseHandle(h)


def tidy():
    exe = own_exe()
    if not exe:
        return
    for leftover in (exe + ".old", exe + ".new"):
        for _ in range(10):  # (the old copy may still be letting go of its file)
            try:
                if os.path.exists(leftover):
                    os.remove(leftover)
                break
            except OSError:
                time.sleep(0.5)
