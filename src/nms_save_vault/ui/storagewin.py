"""The asset storage's window (NMS Savecraft's parked items, GGF 2026-12-06): what the storage
holds, its dated copies in the vault, a copy made now, and an older copy put back. The storage as
it is goes into a copy first, so a put-back is undone the same way."""
from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import messagebox, ttk

from ..core import storage
from ..core.store.errors import StoreError
from . import buttontips
from .dialogs import cap_minsize, keep_on_screen
from .dpi import px, pxs
from .fmt import local_time
from .organizer.ops import _Dialog
from .redact import RedactingTreeview, set_label
from .themeaware import ThemeRegistry
from .tooltip import tip
from .worker import UiWorker, weak

TITLE = "Storage"
MENU_LABEL = "Storage copies..."
WHY = {"backup": "Backup", "restore": "Before a put-back"}
ABOUT = ("NMS Savecraft parks items here (a ship, a multi-tool, a companion), one file each, "
         "in the vault. Every full backup keeps a copy of the storage when it changed.")
NONE_YET = ("The vault has no storage yet: NMS Savecraft makes it when it parks its first "
            "item.")
NO_COPY = "No copy yet: the next full backup makes one."
STORAGE_TIP = ("Items NMS Savecraft parked in the vault, one file each. Every full backup keeps "
               "a copy when it changed; File > Storage copies... puts an older one back.")


def items_text(count: int) -> str:
    return f"{count} item{'s' if count != 1 else ''}"


def summary_text(summary: storage.StorageSummary | None) -> str:
    """``12 items, last changed 2026-12-06 20:34`` (local time); empty when there is none."""
    if summary is None:
        return ""
    count, last = summary
    if last is None:
        return items_text(count)
    return f"{items_text(count)}, last changed {local_time(int(last.timestamp()))}"


def read_summary(vault_root: str | Path | None) -> storage.StorageSummary | None:
    """The storage's summary; None when the vault has no storage, or it cannot be read."""
    if vault_root is None or not (Path(vault_root) / storage.STORAGE_DIR).is_dir():
        return None
    try:
        return storage.summary(vault_root)
    except (StoreError, OSError):
        return None


def copy_line(copy: storage.StorageCopy) -> tuple[str, str, str, str]:
    """A copy's row: when it was made (local time), how many items, its label, why."""
    return (local_time(int(copy.made.timestamp())), str(copy.items), copy.label,
            WHY.get(copy.why, copy.why))


class StorageWindow(_Dialog):
    """Modal. ``on_changed()`` runs after a copy was made or one was put back: both tabs read
    the vault again. ``busy``: a copy or a put-back runs (Esc and Close wait for it)."""

    def __init__(self, master, *, worker: UiWorker, themed: ThemeRegistry, vault_root: Path,
                 on_changed: Callable[[], None] | None = None) -> None:
        super().__init__(master, themed, TITLE)
        self.worker, self.vault_root, self.on_changed = worker, Path(vault_root), on_changed
        self.busy = False
        self.ask = messagebox.askyesno                   # tests replace it
        self.copies: dict[str, storage.StorageCopy] = {}
        pad = px(10)
        foot = ttk.Frame(self, padding=pad)
        foot.pack(side=tk.BOTTOM, fill=tk.X)
        self.close_button = ttk.Button(foot, text="Close", command=self.cancel)
        self.close_button.pack(side=tk.RIGHT)
        self.copy_button = ttk.Button(foot, text="Back up the storage now",
                                      command=self.copy_now)
        self.copy_button.pack(side=tk.RIGHT, padx=pxs(0, 6))
        tip(self.copy_button, buttontips.STORAGE_COPY)
        self.put_back_button = ttk.Button(foot, text="Put this copy back...",
                                          command=self.put_back)
        self.put_back_button.pack(side=tk.RIGHT, padx=pxs(0, 6))
        tip(self.put_back_button, buttontips.STORAGE_PUT_BACK)
        head = ttk.Frame(self, padding=(pad, pad, pad, 0))
        head.pack(side=tk.TOP, fill=tk.X)
        self.head = ttk.Label(head, text="", style="Head.TLabel")
        self.head.pack(side=tk.TOP, anchor="w")
        ttk.Label(head, text=ABOUT, wraplength=px(560), style="Muted.TLabel").pack(
            side=tk.TOP, anchor="w", pady=pxs(2, 0))
        self.status = ttk.Label(self, text="", wraplength=px(560), padding=(pad, 0))
        self.status.pack(side=tk.BOTTOM, fill=tk.X)
        self.tree = RedactingTreeview(self, columns=("made", "items", "label", "why"),
                                      show="headings", height=10, selectmode="browse")
        for key, text, width in (("made", "Copy made", 140), ("items", "Items", 60),
                                 ("label", "Label", 220), ("why", "Why", 130)):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=px(width), stretch=key == "label")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=pad, pady=pad)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._update())
        self.load()
        cap_minsize(self, 600, 320)
        keep_on_screen(self)
        self._ready()

    # --- reading ------------------------------------------------------------------------------

    def load(self) -> None:
        summary = read_summary(self.vault_root)
        set_label(self.head, f"The storage holds {summary_text(summary)}." if summary
                  else NONE_YET)
        try:
            found = storage.copies(self.vault_root)
        except OSError:
            found = []
        self.copies = {c.id: c for c in found}
        self.tree.delete(*self.tree.get_children())
        for c in found:
            self.tree.insert("", "end", iid=c.id, values=copy_line(c))
        set_label(self.status, NO_COPY if not found and summary is not None else "")
        self._update()

    def selected(self) -> storage.StorageCopy | None:
        sel = self.tree.selection()
        return self.copies.get(sel[0]) if sel else None

    def _update(self) -> None:
        has_storage = (self.vault_root / storage.STORAGE_DIR).is_dir()
        self.put_back_button.state(["!disabled"] if self.selected() is not None
                                   and not self.busy else ["disabled"])
        self.copy_button.state(["!disabled"] if has_storage and not self.busy
                               else ["disabled"])
        self.close_button.state(["disabled"] if self.busy else ["!disabled"])

    # --- writing ------------------------------------------------------------------------------

    def put_back(self) -> None:
        chosen = self.selected()
        if chosen is None or self.busy:
            return
        when = local_time(int(chosen.made.timestamp()))
        if not self.ask(
                "Put the storage back",
                f"Put the storage back as it was on {when}?\n\nIt will hold the "
                f"{items_text(chosen.items)} of that copy. The storage as it is now is kept in "
                "the vault first, so you can put it back the same way.", parent=self):
            return
        self._start("Putting the storage back - please wait...")
        self.worker.submit(storage.restore, self.vault_root, chosen.id,
                           on_done=weak(self._put_back_done, when),
                           on_error=weak(self._failed, "The storage was not put back"))

    def copy_now(self) -> None:
        if self.busy:
            return
        self._start("Copying the storage - please wait...")
        self.worker.submit(storage.make_copy, self.vault_root, on_done=weak(self._copied),
                           on_error=weak(self._failed, "No copy was made"))

    def _start(self, text: str) -> None:
        self.busy = True
        set_label(self.status, text)
        self._update()

    def _put_back_done(self, when: str, done: storage.StorageRestore) -> None:
        self.busy = False
        if not self.winfo_exists():
            return
        text = (f"The storage is back as it was on {when}: {done.written} file"
                f"{'s' if done.written != 1 else ''} written, {done.removed} taken out.")
        if done.before:
            text += " The storage as it was is kept as the newest copy."
        self.load()
        set_label(self.status, text)
        if self.on_changed is not None:
            self.on_changed()

    def _copied(self, made: storage.CopyResult) -> None:
        self.busy = False
        if not self.winfo_exists():
            return
        self.load()
        set_label(self.status, "A copy of the storage was made." if made.copy is not None
                  else f"No copy was made: {made.skipped}.")
        if self.on_changed is not None:
            self.on_changed()

    def _failed(self, head: str, exc: BaseException) -> None:
        self.busy = False
        if not self.winfo_exists():
            return
        set_label(self.status, f"{head}: {exc}")
        self._update()
