"""What's new in an update (GGF 2026-12-10): the notes of every release between this version and
the one offered, newest first, read from GitHub, in a window that has the update's buttons, so
the choice is made there."""
from __future__ import annotations

import re
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from .. import __version__, theme, updates
from . import buttontips
from .dialogs import cap_minsize, focus_first, keep_on_screen
from .dpi import px, pxs
from .organizer.ops import _Dialog
from .redact import rtext, set_label
from .themeaware import ThemeRegistry
from .tooltip import tip
from .worker import UiWorker, weak

TITLE = "What's new"
READING = "Reading the release notes from GitHub..."


def plain(body: str) -> str:
    """A release's notes (GitHub markdown) as plain text: no bold marks, no code ticks, links
    as their text, headings and bullets kept as lines."""
    text = body.replace("\r\n", "\n")
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^(\s*)[-*] ", r"\1- ", text, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class UpdateNotesWindow(_Dialog):
    """Modal. ``on_install()`` and ``on_page()`` run after the window closed: install the
    update now, or open its download page; Not now only closes it."""

    def __init__(self, master, *, worker: UiWorker, themed: ThemeRegistry,
                 release: updates.Release, can_install: bool,
                 on_install: Callable[[], None], on_page: Callable[[], None],
                 fetch: Callable[[str, str], list[updates.ReleaseNotes]] | None = None) -> None:
        super().__init__(master, themed, f"{TITLE} in version {release.version}")
        self.release, self.on_install, self.on_page = release, on_install, on_page
        self.busy = False
        pad = px(10)
        foot = ttk.Frame(self, padding=pad)
        foot.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(foot, text="Not now", command=self.cancel).pack(side=tk.RIGHT)
        if can_install:
            self.go = ttk.Button(foot, text="Install update", command=self._install)
            tip(self.go, buttontips.INSTALL_FROM_NOTES)
        else:
            self.go = ttk.Button(foot, text="Open download page", command=self._page)
            tip(self.go, buttontips.PAGE_FROM_NOTES)
        self.go.pack(side=tk.RIGHT, padx=pxs(0, 6))
        self.head = ttk.Label(self, text=f"Version {release.version} is available - you have "
                                         f"{__version__}. Here is what changed since yours.",
                              padding=(pad, pad, pad, 0))
        self.head.pack(side=tk.TOP, anchor="w")
        body = ttk.Frame(self, padding=pad)
        body.pack(fill=tk.BOTH, expand=True)
        self.text = tk.Text(body, wrap="word", height=22, width=84, borderwidth=1,
                            relief="solid", padx=px(8), pady=px(6))
        scroll = ttk.Scrollbar(body, orient=tk.VERTICAL, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.text.tag_configure("version", font=theme.HEADING_FONT, spacing1=px(8),
                                spacing3=px(4))
        self._show(READING)
        cap_minsize(self, 640, 420)
        keep_on_screen(self)
        focus_first(self, self.go)
        self._ready()
        worker.submit(fetch or updates.fetch_notes, __version__, release.version,
                      on_done=weak(self._loaded), on_error=weak(self._failed),
                      background=True)    # a read: never holds up a close or an install

    def _show(self, text: str) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        rtext(self.text, "end", text)
        self.text.configure(state="disabled")

    def _loaded(self, notes: list[updates.ReleaseNotes]) -> None:
        if not self.winfo_exists():
            return
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        if not notes:
            rtext(self.text, "end", "GitHub has no notes for these versions. The download page "
                                    "has the details.")
        for n, note in enumerate(notes):
            if n:
                rtext(self.text, "end", "\n\n")
            when = f"  ({note.date})" if note.date else ""
            rtext(self.text, "end", f"Version {note.version}{when}\n", "version")
            rtext(self.text, "end", plain(note.body) or "(no notes)")
        self.text.configure(state="disabled")
        self.text.see("1.0")

    def _failed(self, exc: BaseException) -> None:
        if self.winfo_exists():
            self._show(f"The release notes could not be read from GitHub ({exc}). You can "
                       "still install the update, or read them on the download page.")

    def _install(self) -> None:
        self.destroy()
        self.on_install()

    def _page(self) -> None:
        self.destroy()
        self.on_page()
