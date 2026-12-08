"""File > Choose vault folder with an empty folder (GGF 2026-12-08: "ask if they want to move the
existing vault contents, or start a brand new one. Especially important if there are items in
storage!"): move the vault there, start a new one there, or nothing. Made-up vaults in tmp_path
only; no real dialog is shown."""
from __future__ import annotations

import pytest

from nms_save_vault import gui
from nms_save_vault.core import api, safety
from nms_save_vault.core.catalog import Vault

from .store_helpers import fingerprint, new_vault


@pytest.fixture
def app(gui_app, tmp_path, monkeypatch):
    root = new_vault(tmp_path)
    folder = api.storage_dir(root)
    with api.storage_lock(root):
        (folder / "ship.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(safety, "_process_names", lambda: [])
    monkeypatch.setattr(gui_app, "vault", Vault(root))
    monkeypatch.setattr(gui_app, "_live_paths", lambda: [])
    switched, said, asked = [], [], []
    monkeypatch.setattr(gui_app, "switch_vault", lambda r: switched.append(r) or True)
    monkeypatch.setattr(gui, "_showinfo", lambda *a, **k: said.append(a))
    monkeypatch.setattr(gui, "_showerror", lambda *a, **k: said.append(a))
    gui_app.switched, gui_app.said, gui_app.asked, gui_app.test_root = switched, said, asked, root

    def answer(key):
        monkeypatch.setattr(gui, "_choose", lambda _m, _t, text, _c: asked.append(text) or key)
    gui_app.answer = answer
    return gui_app


def choose(app, monkeypatch, folder):
    monkeypatch.setattr(gui.filedialog, "askdirectory", lambda **_k: str(folder))
    app.on_choose_vault()


def test_an_empty_folder_asks_and_move_takes_the_vault_there(app, tmp_path, monkeypatch):
    before = {k: v for k, v in fingerprint(app.test_root).items() if not k.endswith(".lock")}
    dest = tmp_path / "new-home"
    dest.mkdir()
    app.answer(gui.MOVE_HERE)
    choose(app, monkeypatch, dest)
    assert "1 item in its storage" in app.asked[0]
    assert app.switched == [dest] and not app.test_root.exists()
    assert {k: v for k, v in fingerprint(dest).items() if not k.endswith(".lock")} == before
    assert "files, all checked" in app.said[-1][1]


def test_start_a_new_vault_leaves_the_vault_where_it_is(app, tmp_path, monkeypatch):
    dest = tmp_path / "new-home"
    dest.mkdir()
    app.answer(gui.NEW_HERE)
    choose(app, monkeypatch, dest)
    assert app.switched == [dest] and (app.test_root / "store" / "FORMAT").is_file()
    assert list(dest.iterdir()) == []


def test_cancel_changes_nothing(app, tmp_path, monkeypatch):
    dest = tmp_path / "new-home"
    dest.mkdir()
    app.answer(None)
    choose(app, monkeypatch, dest)
    assert app.switched == [] and (app.test_root / "store" / "FORMAT").is_file()


def test_a_folder_that_is_not_empty_is_simply_used(app, tmp_path, monkeypatch):
    other = new_vault(tmp_path, "other")
    app.answer(gui.MOVE_HERE)
    choose(app, monkeypatch, other)
    assert app.asked == [] and app.switched == [other]


def test_a_refused_move_says_why_and_keeps_the_vault(app, tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "_process_names", lambda: ["NMSSavecraft.exe"])
    dest = tmp_path / "new-home"
    dest.mkdir()
    app.answer(gui.MOVE_HERE)
    choose(app, monkeypatch, dest)
    assert app.switched == [] and "Close NMS Savecraft" in app.said[-1][1]
    assert (app.test_root / "store" / "FORMAT").is_file() and list(dest.iterdir()) == []
