"""Topmost confirmation dialog for P1P1 OCR screenshots."""

from __future__ import annotations

import tkinter
from typing import Tuple

from PIL import Image, ImageTk

PREVIEW_MIN_SCALE = 0.25
PREVIEW_PREFERRED_SCALE = 0.5
PREVIEW_MAX_SCREEN_WIDTH = 0.8
PREVIEW_MAX_SCREEN_HEIGHT = 0.65


def preview_size(
    image_size: Tuple[int, int],
    screen_size: Tuple[int, int],
    min_scale: float = PREVIEW_MIN_SCALE,
    preferred_scale: float = PREVIEW_PREFERRED_SCALE,
) -> Tuple[int, int]:
    """Size the preview at least 25% of the Arena window, capped to the screen."""
    image_width, image_height = image_size
    screen_width, screen_height = screen_size
    if image_width <= 0 or image_height <= 0:
        return 1, 1

    max_width = max(1, int(screen_width * PREVIEW_MAX_SCREEN_WIDTH))
    max_height = max(1, int(screen_height * PREVIEW_MAX_SCREEN_HEIGHT))
    fit_scale = min(max_width / image_width, max_height / image_height, 1.0)
    scale = min(max(preferred_scale, min_scale), fit_scale)
    if scale < min_scale:
        scale = fit_scale
    width = max(1, int(image_width * scale))
    height = max(1, int(image_height * scale))
    return width, height


def ask_p1p1_screenshot_confirmation(parent, image: Image.Image) -> bool:
    """Show a topmost preview and ask whether to send it for P1P1 OCR."""
    result = {"send": False}
    popup = tkinter.Toplevel(parent)
    popup.title("P1P1 Screenshot")
    popup.resizable(False, False)
    try:
        popup.transient(parent)
    except tkinter.TclError:
        pass
    popup.attributes("-topmost", True)

    screen_size = (popup.winfo_screenwidth(), popup.winfo_screenheight())
    width, height = preview_size(image.size, screen_size)
    preview = image.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(preview)

    question = tkinter.Label(
        popup,
        text="Are you sure you want to send this for P1P1 evaluation?",
        wraplength=max(width, 360),
        justify="center",
        padx=12,
        pady=8,
    )
    preview_label = tkinter.Label(popup, image=photo)
    preview_label.image = photo

    buttons = tkinter.Frame(popup)
    send_button = tkinter.Button(
        buttons, text="Send", command=lambda: _close(popup, result, True)
    )
    cancel_button = tkinter.Button(
        buttons, text="Cancel", command=lambda: _close(popup, result, False)
    )
    send_button.pack(side="left", padx=8, pady=8)
    cancel_button.pack(side="left", padx=8, pady=8)

    question.pack(fill="x")
    preview_label.pack(padx=12, pady=4)
    buttons.pack()

    popup.protocol("WM_DELETE_WINDOW", lambda: _close(popup, result, False))
    popup.update_idletasks()
    _center_on_screen(popup)
    popup.lift()
    popup.focus_force()
    try:
        popup.grab_set()
    except tkinter.TclError:
        pass
    popup.wait_window()
    return result["send"]


def _close(popup, result, send: bool) -> None:
    result["send"] = send
    popup.destroy()


def _center_on_screen(popup) -> None:
    popup.update_idletasks()
    width = popup.winfo_width()
    height = popup.winfo_height()
    screen_width = popup.winfo_screenwidth()
    screen_height = popup.winfo_screenheight()
    x = max(0, (screen_width - width) // 2)
    y = max(0, (screen_height - height) // 2)
    popup.geometry(f"+{x}+{y}")
