"""Hiding the real controller from WoW while the virtual one stands in (3.11), through HidHide
(Nefarius' free driver, its HidHideCLI.exe; no admin needed to use it).

  setup(exe)       lets our own program still see hidden pads (app list), returns a problem or ""
  hide(paths)      hides those controllers and turns hiding on
  show_all()       turns hiding off - every controller visible again (on quit, and the
                   "Show my controller" button; a crash leaves it on until the next start)
Pure parts: pick() chooses which devices to hide from --dev-gaming's answer."""
import json
import os
import subprocess

CLI_PATHS = [r"C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe",
             r"C:\Program Files\Nefarius Software Solutions\HidHide\x86\HidHideCLI.exe"]
DOWNLOAD = "https://github.com/nefarius/HidHide/releases/latest"


def cli():
    for p in CLI_PATHS:
        if os.path.exists(p):
            return p
    return None


def run(*args, timeout=10):
    exe = cli()
    if not exe:
        return None
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # (stdin closed: HidHideCLI waits for more input otherwise and never ends)
    r = subprocess.run([exe] + list(args), capture_output=True, text=True, timeout=timeout, creationflags=flags,
                       stdin=subprocess.DEVNULL)
    return r.stdout


def pick(gaming):
    """(pure) The real controllers to hide: present gaming devices (their HID part that games read).
    gaming = HidHideCLI --dev-gaming's JSON list."""
    out = []
    for g in gaming or []:
        for d in g.get("devices", []):
            if d.get("present") and d.get("gamingDevice") and d.get("deviceInstancePath"):
                out.append(d["deviceInstancePath"])
    return out


def gaming():
    try:
        return json.loads(run("--dev-gaming") or "[]")
    except ValueError:
        return []


def setup(exe):
    """Registers our program so it keeps seeing the pads it hides. "" = ready."""
    if not cli():
        return "HidHide isn't installed (needed so WoW sees only the virtual controller)."
    try:
        listed = run("--app-list") or ""
        if exe.lower() not in listed.lower():
            run("--app-reg", exe)
        return ""
    except Exception as err:
        return "HidHide didn't answer: %s" % err


def listed():
    """(the devices HidHide has on its hide list now)"""
    import re
    return re.findall(r'--dev-hide "([^"]+)"', run("--dev-list") or "")


def hide(paths):
    """Hides exactly these: anything else left on the list from before (an old virtual pad, a pad
    that's gone) comes off it first."""
    if not paths:
        return
    args = []
    for p in listed():
        if p not in paths:
            args += ["--dev-unhide", p]
    for p in paths:
        args += ["--dev-hide", p]
    run(*(args + ["--cloak-on"]))


def show_all():
    try:
        run("--cloak-off")
    except Exception:
        pass


def hidden_now():
    try:
        return "--cloak-on" in (run("--cloak-state") or "")
    except Exception:
        return False
