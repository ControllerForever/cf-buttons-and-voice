"""Tray icon + Start with Windows (3.11). Plain Windows calls, nothing to install.

Tray(on_show, on_quit): an icon by the clock. Click = show the window, right click = Show / Quit.
The callbacks run on the tray's own thread: hand them to the window with a queue.
start_with_windows(on) writes / removes our line under HKCU\\...\\Run (the built exe only)."""
import os
import sys
import threading

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "CFButtonsAndVoice"


def own_exe():
    return os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else None


def run_line(exe):
    """(pure) The Run entry: starts hidden in the tray."""
    return '"%s" --tray' % exe


def start_with_windows(on):
    """Returns True when it's set as asked (False: not the built exe, or refused)."""
    exe = own_exe()
    if sys.platform != "win32" or not exe:
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, run_line(exe))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass
    return True


def starts_with_windows():
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
            return True
    except OSError:
        return False


class Tray(threading.Thread):
    WM_TRAY = 0x8000 + 1  # WM_APP + 1
    ID_SHOW, ID_QUIT = 1, 2

    def __init__(self, tip, on_show, on_quit):
        super().__init__(daemon=True)
        self.tip, self.on_show, self.on_quit = tip, on_show, on_quit
        self.hwnd = None
        self.ok = threading.Event()

    def run(self):
        import ctypes
        from ctypes import wintypes
        user32, shell32, kernel32 = ctypes.windll.user32, ctypes.windll.shell32, ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.DefWindowProcW.restype = LRESULT
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.LoadIconW.restype = wintypes.HICON
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        shell32.ExtractIconW.restype = wintypes.HICON
        shell32.ExtractIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT]
        user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                          wintypes.HWND, ctypes.c_void_p]
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.CreatePopupMenu.restype = wintypes.HMENU

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                        ("szTip", ctypes.c_wchar * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", ctypes.c_wchar * 256), ("uVersion", wintypes.UINT),
                        ("szInfoTitle", ctypes.c_wchar * 64), ("dwInfoFlags", wintypes.DWORD)]

        def proc(hwnd, msg, wp, lp):
            try:
                if msg == self.WM_TRAY:
                    if lp in (0x0202, 0x0203):  # left button up / double click
                        self.on_show()
                    elif lp == 0x0205:  # right button up
                        menu = user32.CreatePopupMenu()
                        user32.AppendMenuW(menu, 0, self.ID_SHOW, "Show")
                        user32.AppendMenuW(menu, 0, self.ID_QUIT, "Quit")
                        pt = wintypes.POINT()
                        user32.GetCursorPos(ctypes.byref(pt))
                        user32.SetForegroundWindow(hwnd)
                        pick = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)  # RETURNCMD
                        user32.DestroyMenu(menu)
                        if pick == self.ID_SHOW:
                            self.on_show()
                        elif pick == self.ID_QUIT:
                            self.on_quit()
                    return 0
                if msg == 0x0010:  # WM_CLOSE
                    shell32.Shell_NotifyIconW(2, ctypes.byref(self.nid))  # NIM_DELETE
                    user32.DestroyWindow(hwnd)
                    return 0
                if msg == 0x0002:  # WM_DESTROY
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                pass
            return user32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)  # (kept alive: Windows calls it)
        inst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.lpfnWndProc = self._proc
        wc.hInstance = inst
        wc.lpszClassName = "CFVoiceTray"
        user32.RegisterClassW(ctypes.byref(wc))
        self.hwnd = user32.CreateWindowExW(0, "CFVoiceTray", "CF Voice", 0, 0, 0, 0, 0, None, None, inst, None)
        icon = None
        exe = own_exe()
        if exe:
            icon = shell32.ExtractIconW(inst, exe, 0)
        if not icon or icon == 1:
            icon = user32.LoadIconW(None, ctypes.c_void_p(32512))  # IDI_APPLICATION
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd, nid.uID, nid.uFlags = self.hwnd, 1, 0x1 | 0x2 | 0x4  # MESSAGE | ICON | TIP
        nid.uCallbackMessage, nid.hIcon, nid.szTip = self.WM_TRAY, icon, self.tip[:127]
        self.nid = nid
        shell32.Shell_NotifyIconW(0, ctypes.byref(nid))  # NIM_ADD
        self.ok.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def stop(self):
        if self.hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
