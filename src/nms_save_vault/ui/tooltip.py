"""Hover text for tree rows and canvas items.

``text_for(widget, key)`` supplies the text ('' to show nothing) and is called only when
the pointer has rested on a row or item, so the text is built on hover, not per refresh
(D6 3.1.7). ``key_at(event)`` names what is under the pointer: a tree's row by default; the
live lists name their slot. Every text is shown through the redaction filter.
"""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable

from .. import theme
from ..core import platform
from .dpi import px
from .redact import shown

# Tooltip colours; the theme swaps these so hover text stays readable in dark mode.
TOOLTIP_STYLE = {"background": "#ffffe0", "foreground": "#1a1a1a", "border": "#9a9a7a"}

#: The widest a hover text gets (design pixels): a longer line wraps, so it never runs off the
#: screen (a tester's screenshot, 2026-12-05).
WRAP = 440


def placed(pointer: tuple[int, int], size: tuple[int, int],
           area: tuple[int, int, int, int], offset: tuple[int, int]) -> tuple[int, int]:
    """Where a hover box of ``size`` goes: below and right of the ``pointer`` by ``offset``,
    left of it when it would run past the right edge of ``area`` (left, top, right, bottom),
    above it when it would run past the bottom, and never outside ``area``."""
    (x, y), (w, h), (left, top, right, bottom), (ox, oy) = pointer, size, area, offset
    gx = x + ox
    if gx + w > right:
        gx = x - ox - w
    gy = y + oy
    if gy + h > bottom:
        gy = y - oy // 2 - h
    gx = max(left, min(gx, right - w))
    gy = max(top, min(gy, bottom - h))
    return gx, gy


def monitor_area(widget, x: int, y: int) -> tuple[int, int, int, int]:
    """The work area (left, top, right, bottom) of the monitor the point is on (without the
    taskbar where the system says it: :func:`platform.monitor_work_area`); else the screen."""
    area = platform.monitor_work_area(x, y)
    if area is not None:
        return area
    return 0, 0, int(widget.winfo_screenwidth()), int(widget.winfo_screenheight())


def tip(widget, text: str | Callable[[], str]) -> "Tooltip":
    """Hover text for a button (or any plain widget): ``text``, or what ``text()`` says when
    the pointer rests on it ('' shows nothing)."""
    def read() -> str:
        return text() if callable(text) else text
    return Tooltip(widget, lambda _w, _k: read(), key_at=lambda _e: "tip")


class Tooltip:
    DELAY_MS = 450

    def __init__(self, widget, text_for: Callable[[tk.Misc, str], str],
                 key_at: Callable[[tk.Event], str | None] | None = None) -> None:
        self.widget = widget
        self.tree = widget          # the name the classic panes use
        widget.hover_tip = self     # what a test (and a reader) finds on the widget
        self.text_for = text_for
        self.key_at = key_at or (lambda event: widget.identify_row(event.y))
        self.window: tk.Toplevel | None = None
        self.row: str | None = None
        self._after: str | None = None
        widget.bind("<Motion>", self._on_motion, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        # Tk runs only the most specific binding of a tag, so a widget's own <Button-1>
        # would hide this one: name the buttons.
        for number in (1, 2, 3):
            widget.bind(f"<ButtonPress-{number}>", self.hide, add="+")
        widget.bind("<Destroy>", self._on_destroy, add="+")

    def _on_motion(self, event) -> None:
        row = self.key_at(event)
        if row == self.row:
            return
        self.row = row
        self._close()
        self._cancel()
        if row:
            x, y = event.x_root, event.y_root
            try:
                self._after = self.widget.after(self.DELAY_MS, lambda: self._show(row, x, y))
            except tk.TclError:                     # the widget is going away
                self._after = None

    def _show(self, row: str, x: int, y: int) -> None:
        self._after = None
        try:
            if not self.widget.winfo_exists():
                return
            text = self.text_for(self.widget, row)
            if not text or row != self.row:
                return
            self._build(text, x, y)
        except tk.TclError:                         # destroyed between the timer and now
            self.window = None

    def _build(self, text: str, x: int, y: int) -> None:
        self.window = tk.Toplevel(self.widget)
        self.window.wm_overrideredirect(True)  # no title bar / border
        self.window.configure(background=TOOLTIP_STYLE["border"])
        tk.Label(
            self.window,
            text=shown(self.widget, text),
            justify="left",
            relief="solid",
            borderwidth=1,
            background=TOOLTIP_STYLE["background"],
            foreground=TOOLTIP_STYLE["foreground"],
            highlightbackground=TOOLTIP_STYLE["border"],
            padx=px(8),
            pady=px(6),
            font=theme.TIP_FONT,
            wraplength=px(WRAP),
        ).pack()
        self.window.update_idletasks()
        size = (self.window.winfo_reqwidth(), self.window.winfo_reqheight())
        gx, gy = placed((x, y), size, monitor_area(self.widget, x, y), (px(16), px(18)))
        self.window.wm_geometry(f"+{gx}+{gy}")

    def hide(self, _event=None) -> None:
        self.row = None
        self._cancel()
        self._close()

    def _on_destroy(self, event=None) -> None:
        if event is not None and event.widget is not self.widget:
            return                                   # a child's Destroy bubbles up the tags
        self.hide()

    def _cancel(self) -> None:
        after, self._after = self._after, None
        if after is not None:
            try:
                self.widget.after_cancel(after)
            except tk.TclError:
                pass

    def _close(self) -> None:
        window, self.window = self.window, None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass
