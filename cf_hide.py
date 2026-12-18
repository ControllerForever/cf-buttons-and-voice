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


# Xbox-style pads have a second side games read through XInput (an XnaComposite / XboxComposite
# device). Hiding only the HID side left the real pad visible to WoW (owner's Scuf, 12-17).
XBOX_CLASSES = ("{d61ca365-5af4-4486-998b-9db4734c6ca3}", "{05f5cfe2-4733-4950-a6bb-07aad01a3a84}")


def pick(gaming, xusb=()):
    """(pure) What to hide: every present controller's HID part and its XInput part - except our
    own virtual pad (its XInput part hangs off the virtual bus, ROOT\\...).
    gaming = HidHideCLI --dev-gaming's JSON list; xusb = [(instance path, parent path)]."""
    virtual = {i.upper() for i, parent in xusb if parent.upper().startswith("ROOT\\")}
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
