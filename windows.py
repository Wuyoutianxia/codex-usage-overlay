"""Read-only Win32 window tracking. No window titles or session inference."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import PureWindowsPath


def api(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


class MonitorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("bounds", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


user = c.WinDLL("user32")
kernel = c.WinDLL("kernel32")
foreground = api(user, "GetForegroundWindow", w.HWND)
owner = api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
visible = api(user, "IsWindowVisible", w.BOOL, w.HWND)
minimized = api(user, "IsIconic", w.BOOL, w.HWND)
monitor = api(user, "MonitorFromWindow", w.HANDLE, w.HWND, w.DWORD)
info = api(user, "GetMonitorInfoW", w.BOOL, w.HANDLE, c.POINTER(MonitorInfo))
rect = api(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
frame = api(c.WinDLL("dwmapi"), "DwmGetWindowAttribute", c.c_long,
            w.HWND, w.DWORD, c.c_void_p, w.DWORD)
open_process = api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
image_path = api(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD,
                 w.LPWSTR, c.POINTER(w.DWORD))
close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
create_mutex = api(kernel, "CreateMutexW", w.HANDLE, c.c_void_p, w.BOOL, w.LPCWSTR)


def claim_instance(role):
    # Keep the handle open until process exit.
    handle = create_mutex(None, False, "Local\\CodexUsageMonitor." + role)
    if not handle:
        raise c.WinError()
    if c.GetLastError() == 183:
        close(handle)
        return False
    return True


def pid(hwnd):
    value = w.DWORD()
    if hwnd:
        owner(hwnd, c.byref(value))
    return value.value


def codex_target(hwnd):
    process = pid(hwnd)
    handle = open_process(0x1000, False, process) if process else None
    if not handle:
        return None
    try:
        size = w.DWORD(32768)
        name = c.create_unicode_buffer(size.value)
        if not image_path(handle, 0, name, c.byref(size)):
            return None
        path = PureWindowsPath(name.value.lower())
        packaged = path.parent.parent.name.startswith("openai.codex_")
        if path.name == "codex.exe" or (packaged and path.name == "chatgpt.exe"):
            return hwnd, process
    finally:
        close(handle)
    return None


def anchor(bounds, origin, scale, area, size, offset):
    from PySide6.QtCore import QPoint
    # Qt keeps Windows screen origins in native pixels but scales distances.
    x = origin.x() + round((bounds.right - origin.x()) / scale) - size.width()
    y = origin.y() + round((bounds.top - origin.y()) / scale)
    return QPoint(max(area.left(), min(x + offset.x(), area.right() + 1 - size.width())),
                  max(area.top(), min(y + offset.y(), area.bottom() + 1 - size.height())))


def position(hwnd, size, offset):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication
    details = MonitorInfo(c.sizeof(MonitorInfo))
    if not info(monitor(hwnd, 2), c.byref(details)):
        return None
    bounds = w.RECT()
    if frame(hwnd, 9, c.byref(bounds), c.sizeof(bounds)) != 0:
        if not rect(hwnd, c.byref(bounds)):
            return None
    origin = QPoint(details.bounds.left, details.bounds.top)
    screen = next((s for s in QGuiApplication.screens() if s.geometry().topLeft() == origin), None)
    if screen is None:
        return None
    return anchor(bounds, origin, screen.devicePixelRatio(), screen.availableGeometry(), size, offset)
