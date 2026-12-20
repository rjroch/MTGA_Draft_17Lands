"""Capture the MTG Arena window for P1P1 OCR (Windows and macOS)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from PIL import Image, ImageGrab

from src.logger import create_logger

logger = create_logger()

WINDOWS_PROCESS_NAMES = {"mtga.exe"}
MACOS_OWNER_NAMES = {"mtga", "magic the gathering arena"}
MIN_WINDOW_AREA = 400 * 300
BLACK_PIXEL_MAX = 12
BLACK_FRAME_RATIO = 0.97
OVERLAY_HIDE_DELAY_SEC = 0.2
PW_RENDERFULLCONTENT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class ArenaCaptureError(Exception):
    """Raised when the Arena window cannot be captured."""


def image_is_mostly_black(image: Image.Image) -> bool:
    """Return True when an image is a failed GPU/window capture (black frame)."""
    gray = image.convert("L")
    pixels = gray.size[0] * gray.size[1]
    if pixels <= 0:
        return True
    dark = sum(gray.histogram()[: BLACK_PIXEL_MAX + 1])
    return (dark / pixels) >= BLACK_FRAME_RATIO


def is_arena_process_name(name: str) -> bool:
    normalized = (name or "").replace("\\", "/")
    return os.path.basename(normalized).lower() in WINDOWS_PROCESS_NAMES


def is_arena_macos_owner(owner: str, window_name: str = "") -> bool:
    owner_l = (owner or "").lower()
    name_l = (window_name or "").lower()
    if owner_l in MACOS_OWNER_NAMES:
        return True
    return owner_l == "mtga" or name_l == "mtga"


def select_largest_window(
    windows: Iterable[Tuple[int, int]],
) -> Optional[int]:
    """Pick the largest (area, handle) pair. `windows` is (area, handle)."""
    best_handle = None
    best_area = 0
    for area, handle in windows:
        if area > best_area:
            best_area = area
            best_handle = handle
    if best_area < MIN_WINDOW_AREA:
        return None
    return best_handle


def select_macos_arena_window(windows: Iterable[Dict]) -> Optional[Dict]:
    """Choose the largest on-screen Arena window from Quartz window dicts."""
    best = None
    best_area = 0
    for window in windows:
        owner = window.get("kCGWindowOwnerName") or ""
        name = window.get("kCGWindowName") or ""
        if not is_arena_macos_owner(owner, name):
            continue
        if window.get("kCGWindowLayer", 0) not in (0, None):
            continue
        bounds = window.get("kCGWindowBounds") or {}
        area = int(bounds.get("Width") or 0) * int(bounds.get("Height") or 0)
        if area > best_area:
            best = window
            best_area = area
    if best_area < MIN_WINDOW_AREA:
        return None
    return best


def capture_arena_window(overlay_window=None) -> Image.Image:
    """Capture the Arena window. Never grabs the full desktop."""
    if sys.platform == "win32":
        return _capture_windows(overlay_window)
    if sys.platform == "darwin":
        return _capture_macos(overlay_window)
    raise ArenaCaptureError(
        "P1P1 OCR window capture is only supported on Windows and macOS"
    )


def _capture_windows(overlay_window) -> Image.Image:
    hwnd = _find_arena_hwnd()
    if not hwnd:
        raise ArenaCaptureError("Could not find the MTG Arena window")

    printed = _capture_hwnd_printwindow(hwnd)
    if printed is not None and not image_is_mostly_black(printed):
        return printed
    logger.warning("PrintWindow returned a blank Arena frame; using window-bounds grab")

    rect = _window_bounds(hwnd)
    if rect is None:
        raise ArenaCaptureError("Could not read the MTG Arena window bounds")
    return _grab_window_bounds(rect, overlay_window, foreground=lambda: _focus_hwnd(hwnd))


def _capture_macos(overlay_window) -> Image.Image:
    window = _find_arena_window_macos()
    if window is None:
        raise ArenaCaptureError("Could not find the MTG Arena window")

    window_id = window.get("kCGWindowNumber")
    captured = _capture_macos_window_id(window_id) if window_id else None
    if captured is not None and not image_is_mostly_black(captured):
        return captured
    logger.warning("macOS window capture was blank; using window-bounds grab")

    rect = _macos_bounds_tuple(window.get("kCGWindowBounds") or {})
    if rect is None:
        raise ArenaCaptureError("Could not read the MTG Arena window bounds")
    return _grab_window_bounds(rect, overlay_window)


def _grab_window_bounds(
    rect: Tuple[int, int, int, int],
    overlay_window,
    foreground: Optional[Callable[[], None]] = None,
) -> Image.Image:
    left, top, right, bottom = rect
    if right - left <= 0 or bottom - top <= 0:
        raise ArenaCaptureError("MTG Arena window bounds are invalid")
    with _overlay_hidden(overlay_window):
        if foreground:
            foreground()
        image = ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)
    if image is None or image.size[0] <= 0:
        raise ArenaCaptureError("Failed to capture the MTG Arena window")
    return image.convert("RGB")


@contextmanager
def _overlay_hidden(overlay_window):
    hidden = []
    try:
        if overlay_window is not None:
            for window in _overlay_windows(overlay_window):
                try:
                    if window.winfo_ismapped():
                        window.withdraw()
                        hidden.append(window)
                except Exception as error:
                    logger.error(error)
            try:
                overlay_window.update_idletasks()
            except Exception:
                pass
            time.sleep(OVERLAY_HIDE_DELAY_SEC)
        yield
    finally:
        for window in hidden:
            try:
                window.deiconify()
                window.attributes("-topmost", True)
            except Exception as error:
                logger.error(error)


def _overlay_windows(overlay_window) -> List:
    windows = [overlay_window]
    try:
        for child in overlay_window.winfo_children():
            try:
                if str(child.winfo_class()) == "Toplevel":
                    windows.append(child)
            except Exception:
                continue
    except Exception:
        pass
    return windows


def _find_arena_hwnd() -> Optional[int]:
    user32 = ctypes_user32()
    candidates = []
    for hwnd in _enum_windows(user32):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            continue
        if not is_arena_process_name(_window_process_name(hwnd)):
            continue
        rect = _window_bounds(hwnd)
        if rect is None:
            continue
        left, top, right, bottom = rect
        area = (right - left) * (bottom - top)
        candidates.append((area, hwnd))
    return select_largest_window(candidates)


def _enum_windows(user32) -> List[int]:
    import ctypes
    from ctypes import wintypes

    hwnds: List[int] = []
    wnd_enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _callback(hwnd, _lparam):
        hwnds.append(hwnd)
        return True

    callback = wnd_enum_proc(_callback)
    user32.EnumWindows(callback, 0)
    return hwnds


def _window_process_name(hwnd: int) -> str:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(260)
        size = wintypes.DWORD(260)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return buf.value
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _window_bounds(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    import ctypes
    from ctypes import wintypes

    rect = wintypes.RECT()
    dwmapi = ctypes.windll.dwmapi
    result = dwmapi.DwmGetWindowAttribute(
        hwnd,
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if result != 0:
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
    return rect.left, rect.top, rect.right, rect.bottom


def _focus_hwnd(hwnd: int) -> None:
    import ctypes

    ctypes.windll.user32.SetForegroundWindow(hwnd)
    time.sleep(OVERLAY_HIDE_DELAY_SEC)


def _capture_hwnd_printwindow(hwnd: int) -> Optional[Image.Image]:
    import ctypes
    from ctypes import wintypes

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class BITMAPINFO(ctypes.Structure):
        _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None

    hwnd_dc = user32.GetWindowDC(hwnd)
    mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
    bitmap = gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
    previous = gdi32.SelectObject(mem_dc, bitmap)
    try:
        printed = user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        if not printed:
            return None
        bmi = BITMAPINFO()
        ctypes.memset(ctypes.byref(bmi), 0, ctypes.sizeof(bmi))
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        buffer = ctypes.create_string_buffer(width * height * 4)
        bits = gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(bmi), 0)
        if bits == 0:
            return None
        image = Image.frombuffer(
            "RGB", (width, height), bytes(buffer), "raw", "BGRX", 0, 1
        )
        return image.copy()
    finally:
        gdi32.SelectObject(mem_dc, previous)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)


def ctypes_user32():
    import ctypes

    return ctypes.windll.user32


def _find_arena_window_macos() -> Optional[Dict]:
    try:
        from Quartz import (
            CGWindowListCopyWindowInfo,
            kCGNullWindowID,
            kCGWindowListExcludeDesktopElements,
            kCGWindowListOptionOnScreenOnly,
        )
    except ImportError as error:
        raise ArenaCaptureError(
            "macOS P1P1 OCR requires Quartz (installed with pynput)"
        ) from error

    options = kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements
    windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) or []
    return select_macos_arena_window(windows)


def _macos_bounds_tuple(bounds: Dict) -> Optional[Tuple[int, int, int, int]]:
    try:
        x = int(bounds["X"])
        y = int(bounds["Y"])
        width = int(bounds["Width"])
        height = int(bounds["Height"])
    except (KeyError, TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return x, y, x + width, y + height


def _capture_macos_window_id(window_id: int) -> Optional[Image.Image]:
    handle, path = tempfile.mkstemp(suffix=".png")
    os.close(handle)
    try:
        result = subprocess.run(
            ["screencapture", "-x", "-l", str(int(window_id)), "-o", path],
            check=False,
            capture_output=True,
        )
        if result.returncode != 0 or not os.path.exists(path) or os.path.getsize(path) == 0:
            logger.error(
                "screencapture failed for Arena window %s: %s",
                window_id,
                result.stderr.decode("utf-8", errors="replace"),
            )
            return None
        with Image.open(path) as image:
            return image.convert("RGB")
    except Exception as error:
        logger.error(error)
        return None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
