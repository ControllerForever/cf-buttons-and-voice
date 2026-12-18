"""Is the game running? (3.11, owner: "Can we connect this application to open with wow?")

Open with WoW: the app starts with Windows hidden in the tray and sleeps until a
Wow*.exe program is running. One look at the process list every 2 seconds
(CreateToolhelp32Snapshot, read only).
"""
import ctypes
import sys

import cf_backbuttons_core as core


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32), ("th32ProcessID", ctypes.c_uint32),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", ctypes.c_uint32),
                ("cntThreads", ctypes.c_uint32), ("th32ParentProcessID", ctypes.c_uint32),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


def programs():
    """The names of the programs running now (Windows), e.g. ["Wow.exe", ...]."""
    if sys.platform != "win32":
        return []
    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    snap = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return []
    names = []
    try:
        e = _Entry()
        e.dwSize = ctypes.sizeof(_Entry)
        ok = k.Process32FirstW(ctypes.c_void_p(snap), ctypes.byref(e))
        while ok:
            names.append(e.szExeFile)
            ok = k.Process32NextW(ctypes.c_void_p(snap), ctypes.byref(e))
    finally:
        k.CloseHandle(ctypes.c_void_p(snap))
    return names


def wow_running():
    return any(core.is_wow_exe(n) for n in programs())
