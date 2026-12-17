"""Install the two free drivers the virtual controller needs (3.11, owner 12-17: "Add install button").

  ViGEmBus  makes the virtual Xbox controller WoW listens to
  HidHide   hides the real controller from WoW while the app runs
Both are Nefarius Software Solutions' official GitHub releases. The app downloads the installer,
checks that it is signed by Nefarius (Windows' own Authenticode check) and runs it; Windows then
asks the player for admin rights. Nothing is installed without that Yes."""
import json
import os
import subprocess
import sys
import urllib.request

DRIVERS = [
    {"id": "vigembus", "name": "ViGEmBus", "service": "ViGEmBus", "repo": "nefarius/ViGEmBus",
     "fallback": "https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe"},
    {"id": "hidhide", "name": "HidHide", "service": "HidHide", "repo": "nefarius/HidHide",
     "fallback": "https://github.com/nefarius/HidHide/releases/download/v1.5.230.0/HidHide_1.5.230_x64.exe"},
]
SIGNER = "Nefarius Software Solutions"
AGENT = "cf-voice-windows"


def installed(service):
    """The driver's service is registered with Windows."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\%s" % service):
            return True
    except OSError:
        return False


def missing():
    return [d for d in DRIVERS if not installed(d["service"])]


def pick_asset(release):
    """(pure) The installer for this PC from a GitHub release answer: an .exe for x64."""
    for a in (release or {}).get("assets", []):
        n = a.get("name", "").lower()
        if n.endswith(".exe") and "x64" in n and a.get("browser_download_url"):
            return a["browser_download_url"]
    return None


def installer_url(d):
    try:
        req = urllib.request.Request("https://api.github.com/repos/%s/releases/latest" % d["repo"],
                                     headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return pick_asset(json.loads(r.read().decode("utf-8"))) or d["fallback"]
    except Exception:
        return d["fallback"]


def download(url, folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, url.rsplit("/", 1)[-1])
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
    return path


def signed_by_nefarius(path):
    """Windows' Authenticode check: a valid signature from Nefarius Software Solutions."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    ps = ("$s = Get-AuthenticodeSignature -LiteralPath $env:CFV_CHECK; "
          "if ($s.Status -eq 'Valid') { $s.SignerCertificate.Subject } else { 'BAD ' + $s.Status }")
    env = dict(os.environ, CFV_CHECK=path)
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                       text=True, timeout=30, env=env, creationflags=flags, stdin=subprocess.DEVNULL)
    return SIGNER in (r.stdout or "") and not (r.stdout or "").startswith("BAD")


def run_installer(path):
    """Runs it with admin rights (Windows asks the player) and waits for it to finish. -> True if it ran."""
    import ctypes
    from ctypes import wintypes

    class SEI(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    sei = SEI()
    sei.cbSize = ctypes.sizeof(SEI)
    sei.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb, sei.lpFile, sei.nShow = "runas", path, 1
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        return False  # (the player said No, or it couldn't start)
    if sei.hProcess:
        ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, 0xFFFFFFFF)
        ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    return True


def install_missing(say=lambda text: None):
    """Downloads, checks and runs each missing installer in turn. -> list of problems ("" none)."""
    folder = os.path.join(os.environ.get("TEMP", "."), "cf-voice-drivers")
    problems = []
    for d in missing():
        try:
            say("Downloading %s..." % d["name"])
            path = download(installer_url(d), folder)
            if not signed_by_nefarius(path):
                problems.append("%s: the download isn't signed by Nefarius - not run." % d["name"])
                os.remove(path)
                continue
            say("Installing %s: click Yes on the Windows prompt, then go through its setup." % d["name"])
            if not run_installer(path):
                problems.append("%s wasn't installed (the Windows prompt was declined)." % d["name"])
                continue
            if not installed(d["service"]):
                problems.append("%s didn't finish installing." % d["name"])
        except Exception as err:
            problems.append("%s: %s" % (d["name"], err))
    return problems
