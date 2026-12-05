"""A beta tester's notes on NMS Save Vault (2026-12-05), as GGF asked them fixed:

5. the details panel was one line high in a smaller window: it keeps a few lines of each page,
   and the live lists scroll instead;
7. "There is an import but not a clear export action": Export... copies a backup out of the
   vault as plain save files;
8. the Empty slot window scared them: it opens, large, with "You are safe! I cannot empty a
   slot.", then the steps."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import pytest

from nms_save_vault.core import operations as ops
from nms_save_vault.core.catalog import Vault

from .store_helpers import fingerprint, new_vault, open_vault_store, steam_live
from .test_store_materialize import _steam_full


# --- 7. Export -------------------------------------------------------------------------------------


def test_a_backup_is_exported_as_plain_save_files_byte_for_byte(tmp_path):
    root = new_vault(tmp_path)
    vault = Vault(root)
    live = steam_live(tmp_path / "live")
    store = open_vault_store(root, live_roots=[tmp_path / "live"])
    entry = _steam_full(store, live)
    before = fingerprint(tmp_path / "live")
    files = ops.export_entry(vault, entry, tmp_path / "usb" / entry.id)
    assert files == len(entry.files)
    assert fingerprint(tmp_path / "usb" / entry.id) == fingerprint(live)
    assert fingerprint(tmp_path / "live") == before                  # nothing live changed


def test_an_export_never_goes_into_the_vault_or_a_full_folder(tmp_path):
    root = new_vault(tmp_path)
    vault = Vault(root)
    live = steam_live(tmp_path / "live")
    store = open_vault_store(root, live_roots=[tmp_path / "live"])
    entry = _steam_full(store, live)
    with pytest.raises(ops.OperationError, match="empty folder outside"):
        ops.export_entry(vault, entry, root / "out")
    full = tmp_path / "full"
    full.mkdir()
    (full / "mine.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ops.OperationError, match="empty folder outside"):
        ops.export_entry(vault, entry, full)
    assert sorted(p.name for p in full.iterdir()) == ["mine.txt"]


def test_export_is_beside_import_in_the_toolbar_and_the_file_menu(gui_app):
    labels = [b.cget("text") for b in gui_app.toolbar.buttons]
    assert labels.index("Export...") == labels.index("Import...") + 1
    export = gui_app.toolbar.buttons[labels.index("Export...")]
    assert "plain save files" in export.hover_tip.text_for(export, "tip")
    file_menu = gui_app.nametowidget(gui_app.menubar.entrycget("File", "menu"))
    entries = [file_menu.entrycget(i, "label") for i in range(file_menu.index("end") + 1)
               if file_menu.type(i) == "command"]
    assert "Export a backup..." in entries


# --- 8. the Empty slot window ----------------------------------------------------------------------


def test_the_empty_slot_window_opens_large_with_you_are_safe(gui_app):
    from nms_save_vault.core.liveops import EmptySlotGuide
    from nms_save_vault.ui.organizer.ops import SAFE_TITLE, StepsWindow

    guide = EmptySlotGuide(None, "Steam slot 4", "steam-local", True, True, None,
                           ("Close No Man's Sky.", "Delete the four files of this slot."))
    window = StepsWindow(gui_app, themed=gui_app.themed, guide=guide)
    try:
        labels = [w for w in _descendants(window) if isinstance(w, ttk.Label)]
        first = labels[0]
        assert first.cget("text") == SAFE_TITLE == "You are safe! I cannot empty a slot."
        assert str(first.cget("style")) == "Title.TLabel"                 # large letters
        assert "Nothing in this window changes your saves" in labels[1].cget("text")
        texts = [str(w.cget("text")) for w in labels]
        assert any(t.startswith("1. Close No Man's Sky") for t in texts)  # then the steps
    finally:
        window.destroy()


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


# --- 5. the details panel --------------------------------------------------------------------------


def test_the_details_keep_a_few_lines_in_a_short_window_and_the_live_lists_scroll(gui_app):
    from nms_save_vault.ui.organizer.detail import PAGE_LINES

    view = gui_app.organizer_view
    was = gui_app.geometry()
    shown_tab = gui_app.current_view() if hasattr(gui_app, "current_view") else None
    try:
        gui_app.geometry("1100x560")
        gui_app.update()
        text = view.detail.summary_text
        line = int(text.tk.call("font", "metrics", text.cget("font"), "-linespace"))
        if text.winfo_ismapped():
            assert text.winfo_height() >= (PAGE_LINES - 1) * line
        canvas = view.live.canvas
        if canvas.winfo_ismapped() and canvas.winfo_height() < int(float(canvas.cget("height"))):
            assert view.live.scroll.winfo_ismapped()                  # the lists scroll
    finally:
        gui_app.geometry(was)
        gui_app.update()
    assert shown_tab is None or gui_app.current_view() == shown_tab


def test_a_slot_is_found_where_the_scrolled_lists_show_it(gui_app):
    live = gui_app.organizer_view.live
    live.canvas.configure(scrollregion=(0, 0, 400, 4000))
    try:
        live.canvas.yview_moveto(0.0)
        live.drawn = {"t": type("D", (), {"box": (0, 500, 100, 540), "slot": None})()}
        assert live.token_at(50, 520) == "t"
        live.canvas.yview_moveto(0.1)                                   # 400 px down
        gui_app.update_idletasks()
        top = live.scrolled_by()
        assert top > 0 and live.token_at(50, 520 - top) == "t"
    finally:
        live.canvas.yview_moveto(0.0)
        live.redraw()
