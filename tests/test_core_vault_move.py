"""Moving a whole vault to another folder (GGF 2026-12-08, for NMS Savecraft's and NMS Save
Vault's Choose vault folder): everything goes, the storage and its copies included, checked; a
move stopped part way leaves the vault as it was; the settings that name the vault follow it."""
from __future__ import annotations

import json
import os
import threading

import pytest

from nms_save_vault.core import api, appinfo, platform, safety, storage, vaultmove

from .store_helpers import fingerprint, new_vault, steam_live


@pytest.fixture
def as_savecraft(monkeypatch):
    monkeypatch.setattr(safety, "_process_names", lambda: [])
    previous = appinfo.set_app("nms-savecraft", "0.1.0")
    yield
    appinfo.set_app(previous.name, previous.version)


@pytest.fixture
def world(tmp_path, as_savecraft):
    """A vault with a backup, a parked item and a copy of the storage."""
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    api.back_up_live(root, [live], label="mine")
    folder = api.storage_dir(root)
    with api.storage_lock(root):
        (folder / "ship.json").write_text('{"ship": 1}', encoding="utf-8")
    api.copy_storage(root, label="kept")
    return root


def files(root):
    return {k: v for k, v in fingerprint(root).items() if not k.endswith(".lock")}


def move(src, dest, **kw):
    return vaultmove.move_vault(src, dest, repoint=False, me="nms-savecraft", **kw)


def test_everything_moves_and_reads_the_same_in_the_new_folder(world, tmp_path):
    before = files(world)
    entries = [e.id for e in api.open_vault(world, live_roots=()).entries()]
    seen = []
    done = move(world, tmp_path / "moved", progress=lambda n, t: seen.append((n, t)))
    dest = tmp_path / "moved"
    assert files(dest) == before                        # every file, its bytes and its time
    assert (done.path, done.files, done.left_behind) == (dest, len(before), ())
    assert done.bytes == sum(s for s, _t, _h in before.values())
    assert seen[-1] == (len(before), len(before))
    assert not world.exists()                           # the old folder is gone
    assert [e.id for e in api.open_vault(dest, live_roots=()).entries()] == entries
    assert api.storage_summary(dest).count == 1 and len(api.storage_copies(dest)) == 1
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_an_empty_folder_takes_the_vault_and_a_full_one_is_refused(world, tmp_path):
    full = tmp_path / "full"
    full.mkdir()
    (full / "x.txt").write_text("x", encoding="utf-8")
    with pytest.raises(api.VaultMoveError, match="not empty") as err:
        move(world, full)
    assert err.value.refused and (full / "x.txt").exists()
    empty = tmp_path / "empty"
    empty.mkdir()
    assert move(world, empty).path == empty and (empty / "store" / "FORMAT").is_file()


def test_a_move_that_may_not_be_made_writes_nothing(world, tmp_path):
    before = files(world)
    live = steam_live(tmp_path / "live2")
    plain = tmp_path / "plain"
    plain.mkdir()
    cases = [(world, world / "inner"), (world, tmp_path), (plain, tmp_path / "a"),
             (world, tmp_path / "no" / "such" / "place")]
    for src, dest in cases:
        with pytest.raises(api.VaultMoveError) as err:
            move(src, dest)
        assert err.value.refused
    with pytest.raises(api.VaultMoveError, match="live save folder"):
        move(world, live / "vault", live_roots=[live])
    assert files(world) == before and not (tmp_path / "a").exists()


def test_a_busy_vault_is_refused(world, tmp_path):
    held, done = threading.Event(), threading.Event()

    def hold():
        with api.storage_lock(world):
            held.set()
            done.wait(20)
    t = threading.Thread(target=hold)
    t.start()
    try:
        held.wait(5)
        with pytest.raises(api.VaultMoveError, match="busy") as err:
            move(world, tmp_path / "moved")
        assert err.value.refused
    finally:
        done.set()
        t.join()
    assert not (tmp_path / "moved").exists()


def test_a_copy_that_fails_leaves_the_vault_as_it_was_and_nothing_in_the_new_place(world,
                                                                                  tmp_path,
                                                                                  monkeypatch):
    before = files(world)
    real, count = safety.copy_and_hash, {"n": 0}

    def failing(src, dst, *a, **k):
        count["n"] += 1
        if count["n"] == 5:
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)
    monkeypatch.setattr(safety, "copy_and_hash", failing)
    with pytest.raises(api.VaultMoveError, match="No space left") as err:
        move(world, tmp_path / "moved")
    assert not err.value.refused
    assert files(world) == before and not (tmp_path / "moved").exists()
    assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".")] == []


def test_what_a_stopped_move_left_is_cleared_by_the_next(world, tmp_path):
    stale = tmp_path / f".moved{vaultmove.STAGING}dead"
    (stale / "store").mkdir(parents=True)
    move(world, tmp_path / "moved")
    assert not stale.exists() and (tmp_path / "moved" / "store" / "FORMAT").is_file()


def test_the_settings_that_name_the_vault_name_its_new_folder(world, tmp_path, monkeypatch):
    env = {"LOCALAPPDATA": str(tmp_path / "Local"), "APPDATA": str(tmp_path / "Roaming"),
           "NMSVAULT_PORTABLE_ROOT": str(tmp_path / "kit")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    host = platform.Host(platform.current_system(), tmp_path / "home", env)
    settings = tmp_path / "Local" / "Programs" / "NMSSaveVault" / "state.json"
    other = tmp_path / "Roaming" / "other-state.json"
    for path, vault in ((settings, world), (other, tmp_path / "elsewhere")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"vault": str(vault), "theme": "dark"}), encoding="utf-8")
    pointer = state_pointer = vaultmove.state.pointer_path(host)
    pointer.parent.mkdir(parents=True, exist_ok=True)
    pointer.write_text(json.dumps({"vault": str(world), "state": str(settings)}),
                       encoding="utf-8")
    dest = tmp_path / "moved"
    done = vaultmove.move_vault(world, dest, me="nms-savecraft", host=host)
    assert {os.path.normcase(p) for p in map(str, done.repointed)} >= {
        os.path.normcase(str(state_pointer)), os.path.normcase(str(settings))}
    assert json.loads(settings.read_text(encoding="utf-8")) == {"vault": str(dest),
                                                                "theme": "dark"}
    assert json.loads(pointer.read_text(encoding="utf-8"))["vault"] == str(dest)
    assert json.loads(other.read_text(encoding="utf-8"))["vault"] == str(tmp_path / "elsewhere")


def test_the_other_app_running_refuses_the_move(world, tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "_process_names", lambda: ["explorer.exe", "NMSSaveVault.exe"])
    with pytest.raises(api.VaultMoveError, match="Close NMS Save Vault") as err:
        api.move_vault(world, tmp_path / "moved", update_pointer=False)
    assert err.value.refused and world.is_dir()
    assert vaultmove.running_apps("nms-save-vault", lambda: ["NMSSaveVault.exe"]) == []
    assert vaultmove.running_apps("nms-save-vault", lambda: ["nmssavecraft.exe"]) == \
        ["NMS Savecraft"]


def test_only_a_named_app_moves_the_vault_through_the_api(world, tmp_path):
    previous = appinfo.set_app("nms-save-vault", "0.0.1")
    try:
        with pytest.raises(ValueError, match="set_app"):
            api.move_vault(world, tmp_path / "moved")
    finally:
        appinfo.set_app(previous.name, previous.version)
    assert storage.STORAGE_DIR in {p.name for p in world.iterdir()}


def test_settings_that_use_the_default_vault_follow_it_when_it_is_the_one_moved(tmp_path,
                                                                                monkeypatch):
    """Savecraft 334: a default install's settings name no vault ("vault": null): NMS Save
    Vault uses the default folder then. Moving that folder makes them name the new one; another
    app's file, and the settings when another vault is moved, stay as they are."""
    env = {"LOCALAPPDATA": str(tmp_path / "Local"), "APPDATA": str(tmp_path / "Roaming")}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    host = platform.Host(platform.current_system(), tmp_path / "home", env)
    settings = tmp_path / "Local" / "Programs" / "NMSSaveVault" / "state.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"vault": None, "sources": [], "theme": "dark"}),
                        encoding="utf-8")
    default, dest = tmp_path / "_SaveVault", tmp_path / "moved"
    assert vaultmove.repoint_settings(tmp_path / "other", dest, host, default=default) == []
    assert json.loads(settings.read_text(encoding="utf-8"))["vault"] is None
    done = vaultmove.repoint_settings(default, dest, host, default=default)
    assert done == [settings]
    assert json.loads(settings.read_text(encoding="utf-8")) == {
        "vault": str(dest), "sources": [], "theme": "dark"}
    back = vaultmove.repoint_settings(dest, default, host, default=default)   # and back home
    assert back == [settings]
    assert json.loads(settings.read_text(encoding="utf-8"))["vault"] == str(default)
