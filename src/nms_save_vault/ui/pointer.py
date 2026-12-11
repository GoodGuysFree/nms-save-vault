"""Mouse bindings that Tk 8.6 spells differently on each windowing system (REVIEW_NMSVAULT
VAULT-07): the wheel is ``<MouseWheel>`` on Windows and macOS but buttons 4 and 5 on X11
(Linux), and the right button is ``<Button-3>`` on Windows and X11 but ``<Button-2>`` on
macOS, where Control-click opens a context menu too."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable


def windowing_system(widget: tk.Misc) -> str:
    """``win32``, ``aqua`` (macOS) or ``x11``."""
    try:
        return str(widget.tk.call("tk", "windowingsystem"))
    except tk.TclError:
        return ""


def bind_context_menu(widget: tk.Misc, handler: Callable[[tk.Event], object]) -> None:
    """``handler`` on a right-click, however this platform sends one."""
    if windowing_system(widget) == "aqua":
        for sequence in ("<Button-2>", "<Control-Button-1>"):
            widget.bind(sequence, handler)
    else:
        widget.bind("<Button-3>", handler)


def bind_wheel(widget: tk.Misc, handler: Callable[[tk.Event], object]) -> None:
    """``handler`` on the mouse wheel; on X11 the event carries ``delta`` as on Windows
    (+120 up, -120 down), so one handler serves every platform."""
    widget.bind("<MouseWheel>", handler, add="+")
    if windowing_system(widget) != "x11":
        return

    def button(delta: int) -> Callable[[tk.Event], object]:
        def on(event: tk.Event) -> object:
            event.delta = delta
            return handler(event)
        return on

    widget.bind("<Button-4>", button(120), add="+")
    widget.bind("<Button-5>", button(-120), add="+")
