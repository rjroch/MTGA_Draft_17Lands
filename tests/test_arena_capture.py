from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from src.arena_capture import (
    ArenaCaptureError,
    capture_arena_window,
    image_is_mostly_black,
    is_arena_macos_owner,
    is_arena_process_name,
    select_largest_window,
    select_macos_arena_window,
)


def test_is_arena_process_name():
    assert is_arena_process_name(r"C:\Program Files\Wizards of the Coast\MTGA\MTGA.exe")
    assert is_arena_process_name("MTGA.exe")
    assert not is_arena_process_name("chrome.exe")


def test_is_arena_macos_owner():
    assert is_arena_macos_owner("MTGA")
    assert is_arena_macos_owner("Magic The Gathering Arena")
    assert not is_arena_macos_owner("Safari")


def test_image_is_mostly_black():
    black = Image.new("RGB", (100, 100), (0, 0, 0))
    mixed = Image.new("RGB", (100, 100), (40, 80, 20))
    assert image_is_mostly_black(black)
    assert not image_is_mostly_black(mixed)


def test_select_largest_window_ignores_tiny_windows():
    assert select_largest_window([(100, 1), (200, 2)]) is None
    assert select_largest_window([(400 * 300, 7), (800 * 600, 9)]) == 9


def test_select_macos_arena_window():
    windows = [
        {
            "kCGWindowOwnerName": "Safari",
            "kCGWindowName": "GitHub",
            "kCGWindowLayer": 0,
            "kCGWindowNumber": 1,
            "kCGWindowBounds": {"Width": 1920, "Height": 1080},
        },
        {
            "kCGWindowOwnerName": "MTGA",
            "kCGWindowName": "MTGA",
            "kCGWindowLayer": 0,
            "kCGWindowNumber": 42,
            "kCGWindowBounds": {"X": 10, "Y": 20, "Width": 1280, "Height": 720},
        },
        {
            "kCGWindowOwnerName": "MTGA",
            "kCGWindowName": "menu",
            "kCGWindowLayer": 25,
            "kCGWindowNumber": 43,
            "kCGWindowBounds": {"Width": 2000, "Height": 2000},
        },
    ]
    selected = select_macos_arena_window(windows)
    assert selected["kCGWindowNumber"] == 42


def test_capture_arena_window_unsupported_on_linux():
    with patch("src.arena_capture.sys.platform", "linux"):
        with pytest.raises(ArenaCaptureError, match="Windows and macOS"):
            capture_arena_window()


@patch("src.arena_capture.ImageGrab.grab")
@patch("src.arena_capture.time.sleep", return_value=None)
def test_windows_falls_back_to_bounds_grab_when_printwindow_is_black(
    _sleep, mock_grab
):
    bounds_image = Image.new("RGB", (64, 48), (30, 80, 10))
    mock_grab.return_value = bounds_image
    overlay = MagicMock()
    overlay.winfo_ismapped.return_value = True
    overlay.winfo_children.return_value = []

    with patch("src.arena_capture.sys.platform", "win32"):
        with patch("src.arena_capture._find_arena_hwnd", return_value=123):
            with patch(
                "src.arena_capture._capture_hwnd_printwindow",
                return_value=Image.new("RGB", (64, 48), (0, 0, 0)),
            ):
                with patch(
                    "src.arena_capture._window_bounds", return_value=(10, 20, 74, 68)
                ):
                    with patch("src.arena_capture._focus_hwnd"):
                        image = capture_arena_window(overlay)

    mock_grab.assert_called_once_with(bbox=(10, 20, 74, 68), all_screens=True)
    overlay.withdraw.assert_called_once()
    overlay.deiconify.assert_called_once()
    assert image.size == (64, 48)


@patch("src.arena_capture.sys.platform", "darwin")
@patch("src.arena_capture._find_arena_window_macos")
def test_macos_uses_window_id_capture(mock_find):
    mock_find.return_value = {
        "kCGWindowNumber": 42,
        "kCGWindowBounds": {"X": 0, "Y": 0, "Width": 1280, "Height": 720},
    }
    captured = Image.new("RGB", (1280, 720), (12, 40, 8))
    with patch("src.arena_capture._capture_macos_window_id", return_value=captured):
        image = capture_arena_window()
    assert image.size == (1280, 720)
