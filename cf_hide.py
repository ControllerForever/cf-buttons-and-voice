"""Hiding the real controller from WoW while the virtual one stands in (3.11), through HidHide
(Nefarius' free driver, its HidHideCLI.exe; no admin needed to use it).

  setup(exe)       lets our own program still see hidden pads (app list), returns a problem or ""
  hide(paths)      hides those controllers and turns hiding on
  show_all()       takes back what WE hid (quit, option off, virtual pad gone)
  leftover()       a copy of ours that died left its hiding on

HidHide's setting outlives our program and even a restart of the PC. So before anything is hidden
(3.12.6, owner: "people will have issues and not know how to fix"):
  - Guard: a small waiting cmd.exe that shows the controller again the moment this program is gone,
    however it went (crash, Task Manager, taskkill /T /F);
  - a RunOnce line does the same at the next sign-in (PC crash, power loss, sign-out);
  - hidden.json says what is ours, so what another program hid stays hidden.
Pure parts: pick(), plan(), undo_args(), guard_line()."""
import json
import os
import subprocess
import threading
import time

CLI_PATHS = [r"C:\Program Files\Nefarius Software Solutions\HidHide\x64\HidHideCLI.exe",
             r"C:\Program Files\Nefarius Software Solutions\HidHide\x86\HidHideCLI.exe"]
DOWNLOAD = "https://github.com/nefarius/HidHide/releases/latest"
NO_WINDOW = 0x08000000
BREAKAWAY = 0x01000000  # (CREATE_BREAKAWAY_FROM_JOB)
RUNONCE_KEY = r"Software\Microsoft\Windows\CurrentVersion\RunOnce"
RUNONCE_NAME = "CFVoiceShowController"
LOCK = threading.RLock()


def cli():
    for p in CLI_PATHS:
        if os.path.exists(p):
            return p
    return None


def cli_cmd():
    """The program to call, as a list (the tests put a stand-in here)."""
    exe = cli()
    return [exe] if exe else None


def call(*args, timeout=10):
    """-> (exit code, output); (None, None) without HidHide."""
    cmd = cli_cmd()
    if not cmd:
        return None, None
    # (stdin closed: HidHideCLI waits for more input otherwise and never ends)
    r = subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=timeout,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout


def run(*args, timeout=10):
    return call(*args, timeout=timeout)[1]


def do(*args):
    """A change. HidHide lets in one program at a time: busy = tried again. True = done."""
    for n in range(6):
        if n:
            time.sleep(0.3)
        try:
            code = call(*args)[0]
        except Exception:
            code = 1
        if code is None:
            return False
        if code == 0:
            return True
    return False


# Xbox-style pads have a second side games read through XInput (an XnaComposite / XboxComposite
# device). Hiding only the HID side left the real pad visible to WoW (owner's Scuf, 12-17).
XBOX_CLASSES = ("{d61ca365-5af4-4486-998b-9db4734c6ca3}", "{05f5cfe2-4733-4950-a6bb-07aad01a3a84}")


def virtual_ids(xusb):
    return {i.upper() for i, parent in xusb if parent.upper().startswith("ROOT\\")}


def pick(gaming, xusb=()):
    """(pure) What to hide: every present controller's HID part and its XInput part - except our
    own virtual pad (its XInput part hangs off the virtual bus, ROOT\\...).
    gaming = HidHideCLI --dev-gaming's JSON list; xusb = [(instance path, parent path)]."""
    virtual = virtual_ids(xusb)
    out = []
    for g in gaming or []:
        for d in g.get("devices", []):
            if d.get("present") and d.get("gamingDevice") and d.get("deviceInstancePath") \
                    and str(d.get("baseContainerDeviceInstancePath", "")).upper() not in virtual:
                out.append(d["deviceInstancePath"])
    for i, parent in xusb:
        if i.upper() not in virtual:
            out.append(i)
    return out


def xusb_devices():
    """[(instance path, parent path)] of the Xbox-style pads plugged in now (Windows, read only)."""
    try:
        import ctypes
        from ctypes import wintypes as W
    except Exception:
        return []

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    class DEVINFO(ctypes.Structure):
        _fields_ = [("cbSize", W.DWORD), ("ClassGuid", GUID), ("DevInst", W.DWORD), ("Reserved", ctypes.c_void_p)]

    try:
        sa, cm = ctypes.windll.setupapi, ctypes.windll.cfgmgr32
    except Exception:
        return []
    sa.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    sa.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, W.DWORD, ctypes.POINTER(DEVINFO)]
    sa.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]

    def dev_id(inst):
        buf = ctypes.create_unicode_buffer(400)
        return buf.value if cm.CM_Get_Device_IDW(inst, buf, 400, 0) == 0 else ""

    out = []
    for text in XBOX_CLASSES:
        h = text.strip("{}").split("-")
        g = GUID(int(h[0], 16), int(h[1], 16), int(h[2], 16), (ctypes.c_ubyte * 8)(*bytes.fromhex(h[3] + h[4])))
        info = sa.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 2)  # DIGCF_PRESENT
        if not info or info == ctypes.c_void_p(-1).value:
            continue
        try:
            i = 0
            while True:
                d = DEVINFO()
                d.cbSize = ctypes.sizeof(DEVINFO)
                if not sa.SetupDiEnumDeviceInfo(info, i, ctypes.byref(d)):
                    break
                parent = W.DWORD()
                me = dev_id(d.DevInst)
                up = dev_id(parent.value) if cm.CM_Get_Parent(ctypes.byref(parent), d.DevInst, 0) == 0 else ""
                if me:
                    out.append((me, up))
                i += 1
        finally:
            sa.SetupDiDestroyDeviceInfoList(info)
    return out


def wanted():
    """The real controllers to hide now (both parts each)."""
    return pick(gaming(), xusb_devices())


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
            if load_state() is None and not used_before(listed):
                save_state([], False)  # (first time here: whatever is hidden now isn't ours)
            run("--app-reg", exe)
        return ""
    except Exception as err:
        return "HidHide didn't answer: %s" % err


def listed():
    """(the devices HidHide has on its hide list now)"""
    import re
    return re.findall(r'--dev-hide "([^"]+)"', run("--dev-list") or "")


# ---- what is ours ----

def state_path():
    import cf_backbuttons_core as core
    return os.path.join(os.path.dirname(core.config_path()), "hidden.json")


def load_state():
    """{"mine": [device...], "keep_cloak": another program had hiding on before us}, None = no file:
    never hidden anything, or an older version (before 3.12.6) did."""
    try:
        with open(state_path(), encoding="utf-8") as f:
            st = json.load(f)
        return {"mine": [str(p) for p in st["mine"]], "keep_cloak": bool(st.get("keep_cloak"))}
    except Exception:
        return None


def save_state(mine, keep_cloak):
    try:
        os.makedirs(os.path.dirname(state_path()), exist_ok=True)
        tmp = state_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"mine": list(mine), "keep_cloak": bool(keep_cloak)}, f)
        os.replace(tmp, state_path())
    except OSError:
        pass


def plan(paths, before, cloak, state, virtual=()):
    """(pure) paths = the real pads now, before = HidHide's list, cloak = hiding on now.
    -> (mine, keep_cloak, args). No state file = an older version of ours: its whole list was ours."""
    others = [] if state is None else [p for p in before if p not in state["mine"]]
    keep = state["keep_cloak"] if state and state["mine"] else bool(cloak and others)
    mine = [p for p in paths if p not in others]
    args = []
    for p in before:
        # (an old virtual pad on the list would hide our own from WoW)
        if p.upper() in virtual or (p not in paths and p not in others):
            args += ["--dev-unhide", p]
    for p in mine:
        args += ["--dev-hide", p]
    return mine, keep, args + ["--cloak-on"]


def undo_args(mine, keep_cloak):
    """(pure) What takes our hiding back and leaves another program's alone."""
    args = []
    for p in mine:
        args += ["--dev-unhide", p]
    return args + ([] if keep_cloak else ["--cloak-off"])


def used_before(apps):
    """(pure) A CF Buttons and Voice (from any folder) is on HidHide's program list already."""
    import sys
    return "cfbuttonsandvoice" in apps.lower() or os.path.abspath(sys.executable).lower() in apps.lower()


def leftover():
    """Our hiding is still on from a copy that died."""
    st = load_state()
    if st is not None:
        return bool(st["mine"])
    try:
        return hidden_now() and used_before(run("--app-list") or "")
    except Exception:
        return False


# ---- making sure it always ends ----

def quoted(parts):
    """(pure) The switches stay bare: HidHideCLI doesn't know "--cloak-off" in quotes, and still
    answers 0 (measured 12-21)."""
    return " ".join(p if p.startswith("--") else '"%s"' % p for p in parts)


def guard_line(cmd, args):
    """(pure) What the waiting cmd.exe does: set /p waits on our pipe. A line in it = stand down.
    The pipe breaking (we're gone) leaves CF_STOP empty: undo, again each second while HidHide is
    busy, for up to a minute."""
    return ("set /p CF_STOP=&if not defined CF_STOP for /l %i in (1,1,60) do @(" + quoted(cmd + args)
            + " <nul >nul 2>nul&&exit||ping -n 2 127.0.0.1 >nul)")


def caret(text):
    """(pure) text passed through one cmd.exe untouched."""
    return "".join("^" + c if c in '"&<>|()^' else c for c in text)


class Guard:
    """The waiting cmd.exe. It is started by a cmd.exe that ends at once, so it is in no process tree
    with us, and out of our job when Windows allows it. It costs nothing while it waits."""

    def __init__(self, cmd, args):
        shell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe")
        line = '"%s" /d /s /c "start "" /b "%s" /d /s /c %s"' % (
            shell, shell, caret('"' + guard_line(cmd, args) + '"'))
        env = {k: v for k, v in os.environ.items() if k.upper() != "CF_STOP"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # (cf_hush's guard starts our own exe: it must unpack afresh)
        for flags in (NO_WINDOW | BREAKAWAY, NO_WINDOW):
            try:
                p = subprocess.Popen(line, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     creationflags=flags, cwd=os.path.dirname(shell), env=env)
                break
            except PermissionError:  # (a job that lets nothing out)
                if flags == NO_WINDOW:
                    raise
        self.pipe = p.stdin
        p.wait(10)

    def stand_down(self):
        try:
            self.pipe.write(b"stop\r\n")
            self.pipe.flush()
        except OSError:
            pass
        self.let_go()

    def let_go(self):
        """Closes the pipe: the guard acts now (unless it was told to stand down)."""
        try:
            self.pipe.close()
        except OSError:
            pass


GUARD = {"guard": None, "args": None}


def arm(args):
    """The guard and the sign-in line for these undo steps (the old guard goes once the new one waits)."""
    old = GUARD["guard"]
    if old is None or GUARD["args"] != args:
        GUARD["guard"], GUARD["args"] = Guard(cli_cmd(), args), args
        if old is not None:
            old.stand_down()
    sign_in(args)


def disarm(done):
    """done = already undone; else the guard does it."""
    old, GUARD["guard"], GUARD["args"] = GUARD["guard"], None, None
    if old is not None:
        (old.stand_down if done else old.let_go)()
    if done:
        sign_in(None)


def sign_in(args):
    """Writes / removes the RunOnce line: Windows runs it once at the next sign-in."""
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUNONCE_KEY) as k:
            if args:
                winreg.SetValueEx(k, RUNONCE_NAME, 0, winreg.REG_SZ, sign_in_line(cli_cmd(), args))
            else:
                try:
                    winreg.DeleteValue(k, RUNONCE_NAME)
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def sign_in_line(cmd, args):
    """(pure) Short (Windows asks for under 260 letters): hiding off is enough, the list is tidied by
    our next start; the devices one by one only when another program's hiding has to stay on."""
    if "--cloak-off" in args:
        args = ["--cloak-off"]
    return 'cmd /d /s /c "%s <nul"' % quoted(cmd + args)


def hide(paths, still=None):
    """Hides exactly these of ours. still() is asked last thing: False = not wanted any more.
    True = hidden. Raises when the guard can't be set: then nothing is hidden."""
    if not paths:
        return False
    with LOCK:
        if still is not None and not still():
            return False
        state = load_state()
        mine, keep, args = plan(paths, listed(), hidden_now(), state, virtual_ids(xusb_devices()))
        # (undo is ready before anything is hidden)
        arm(undo_args(mine, keep))
        save_state(mine, keep)
        return do(*args)


def is_hidden(paths):
    """Hiding is on and these are on the list."""
    return hidden_now() and set(paths) <= set(listed())


def show_all():
    """Takes our hiding back. Another program's stays."""
    with LOCK:
        state = load_state()
        if state is None:
            state = {"mine": listed(), "keep_cloak": False} if leftover() else {"mine": [], "keep_cloak": False}
        if not state["mine"]:
            disarm(True)
            return True
        done = do(*undo_args(state["mine"], state["keep_cloak"]))
        disarm(done)
        if done:
            save_state([], False)
        return done


def hidden_now():
    try:
        return "--cloak-on" in (run("--cloak-state") or "")
    except Exception:
        return False
