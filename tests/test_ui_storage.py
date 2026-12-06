"""The asset storage in NMS Save Vault's windows (GGF 2026-12-06): a Storage row beside the live
folders with its item count and last change, the same on the Organizer's live bar, its copies
in File > Storage copies..., an older copy put back there, and every full backup copying it.
Made-up vaults in tmp_path only; no real dialog is shown."""
from __future__ import annotations

import os
import time

import pytest

from nms_save_vault import gui
from nms_save_vault.core import api, safety, storage
from nms_save_vault.core.catalog import Vault
from nms_save_vault.ui import storagewin
from nms_save_vault.ui.fmt import local_time

from .store_helpers import new_vault


def _wait(app, condition, timeout: float = 30.0) -> None:
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        app.update()
        time.sleep(0.005)


def park(root, name, text):
    folder = api.storage_dir(root)
    with api.storage_lock(root):
        (folder / f"{name}.part").write_text(text, encoding="utf-8")
        os.replace(folder / f"{name}.part", folder / name)


def contents(root):
    return {p.name: p.read_text(encoding="utf-8") for p in (root / storage.STORAGE_DIR).iterdir()}


def _storage_rows(app):
    return [row for row in app.live_tree.get_children("")
            if (app._meta_for(app.live_tree, row) or {}).get("type") == "storage"]


@pytest.fixture
def app(gui_app, tmp_path, monkeypatch):
    root = new_vault(tmp_path)
    changed = []
    monkeypatch.setattr(safety, "is_game_running", lambda: False)
    monkeypatch.setattr(gui_app, "vault", Vault(root))
    monkeypatch.setattr(gui_app, "vault_changed", lambda *a, **k: changed.append(1))
    gui_app.changed, gui_app.test_root = changed, root
    yield gui_app
    win = gui_app.__dict__.get("storage_window")
    if win is not None and win.winfo_exists():
        win.busy = False
        win.destroy()
    gui_app.storage_window = None
    for row in _storage_rows(gui_app):
        gui_app.live_tree.delete(row)
    gui_app.organizer_view.live.set_storage("")
    gui_app.update()


# --- what the storage holds, beside the live folders ---------------------------------------------


def test_the_storage_shows_beside_the_live_folders_once_the_vault_has_one(app):
    root = app.test_root
    app._add_storage()
    assert _storage_rows(app) == [] and app.organizer_view.live.storage_text == ""
    park(root, "a.json", "{}")
    park(root, "b.json", "{}")
    app._add_storage()
    [row] = _storage_rows(app)
    assert app.live_tree.item(row, "text") == "Storage"
    [items] = app.live_tree.get_children(row)
    count, last = api.storage_summary(root)
    values = app.live_tree.item(items, "values")
    assert (values[0], values[3]) == ("2 items", local_time(int(last.timestamp())))
    bar = app.organizer_view.live
    assert bar.storage_text == f"2 items, last changed {local_time(int(last.timestamp()))}"
    assert bar.storage_label.winfo_manager() == "pack"
    assert str(bar.storage_label.cget("text")).startswith("Storage: 2 items")


def test_the_words_for_the_storage():
    assert storagewin.items_text(1) == "1 item" and storagewin.items_text(0) == "0 items"
    assert storagewin.summary_text(None) == ""
    assert storagewin.summary_text(storage.StorageSummary(3, None)) == "3 items"


# --- full backups ----------------------------------------------------------------------------------


def test_backing_up_everything_copies_the_storage_and_says_so(app):
    root = app.test_root
    assert gui._copy_storage(root) is None                     # no storage: no line
    assert "Storage" not in gui._backup_all_text([], {}, None)
    park(root, "a.json", "{}")
    made = gui._copy_storage(root)
    assert made.copy is not None
    assert f"Storage: 1 item, copy '{made.copy.id}'" in gui._backup_all_text([], {}, made)
    again = gui._copy_storage(root)
    assert "Storage: no new copy, nothing changed since the last copy" in \
        gui._backup_all_text([], {}, again)
    assert "Storage: NOT copied - busy" in gui._backup_all_text([], {}, "busy")


# --- the window: its copies, one made now, an older one put back -----------------------------------


def test_the_window_lists_the_copies_and_puts_an_older_one_back(app):
    root = app.test_root
    park(root, "a.json", "A1")
    first = api.copy_storage(root, label="first")
    park(root, "a.json", "A2")
    second = api.copy_storage(root)
    park(root, "a.json", "A3")                                  # not in any copy yet
    win = app.open_storage()
    assert list(win.tree.get_children("")) == [second.id, first.id]
    assert win.tree.item(first.id, "values")[1:3] == ("1", "first")
    assert win.put_back_button.instate(["disabled"])
    win.tree.selection_set(first.id)
    app.update()
    assert not win.put_back_button.instate(["disabled"])
    asked = []
    win.ask = lambda title, text, **_k: asked.append(text) or False
    win.put_back()
    assert asked and contents(root) == {"a.json": "A3"}         # said no: nothing changed
    win.ask = lambda *_a, **_k: True
    win.put_back()
    _wait(app, lambda: not win.busy)
    assert contents(root) == {"a.json": "A1"} and app.changed
    assert "back as it was" in str(win.status.cget("text"))
    assert len(win.tree.get_children("")) == 3                 # the storage as it was, kept


def test_the_window_makes_a_copy_now_only_when_the_storage_changed(app):
    root = app.test_root
    park(root, "a.json", "A1")
    win = app.open_storage()
    assert str(win.status.cget("text")) == storagewin.NO_COPY
    win.copy_now()
    _wait(app, lambda: not win.busy)
    assert str(win.status.cget("text")) == "A copy of the storage was made."
    assert len(win.tree.get_children("")) == 1
    win.copy_now()
    _wait(app, lambda: not win.busy)
    assert "nothing changed" in str(win.status.cget("text"))


def test_without_a_storage_the_window_says_so_and_copies_nothing(app):
    win = app.open_storage()
    assert str(win.head.cget("text")) == storagewin.NONE_YET
    assert win.copy_button.instate(["disabled"]) and win.put_back_button.instate(["disabled"])


def test_restore_with_the_storage_selected_opens_its_window(app):
    park(app.test_root, "a.json", "{}")
    app._add_storage()
    [row] = _storage_rows(app)
    app.live_tree.selection_set(row)
    app._active_tree = app.live_tree
    before = app.current_view()
    app.show_view(gui.CLASSIC)
    try:
        app.on_restore()
        assert app.storage_window is not None and app.storage_window.winfo_exists()
    finally:
        app.show_view(before)


def test_the_menus_lead_to_the_storage(app, monkeypatch):
    park(app.test_root, "a.json", "{}")
    app._add_storage()
    [row] = _storage_rows(app)
    posted = []
    monkeypatch.setattr(app, "_post_menu", lambda menu, *_a: posted.append(menu))
    app._context_menu(app.live_tree, row, 0, 0)
    menu = posted[0]
    labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
              if menu.type(i) == "command"]
    assert storagewin.MENU_LABEL in labels
    file_menu = app.nametowidget(app.menubar.entrycget(0, "menu"))
    assert storagewin.MENU_LABEL in [file_menu.entrycget(i, "label")
                                     for i in range(file_menu.index("end") + 1)
                                     if file_menu.type(i) == "command"]
