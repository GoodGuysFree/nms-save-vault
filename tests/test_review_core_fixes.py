"""The fixes of the independent core review (REVIEW_CORE.md, 2026-12-11) that a release needs:
CORE-02 (an Xbox plan shared by two slots is finalized and rolled back once; recovery checks the
new blobs first), CORE-03 (every NMS Save Vault settings file follows a moved default vault),
CORE-04 (GOG's owner code; rehomed falls back to the player record), CORE-05 (a capture tries
again while thinning keeps removing its copies), CORE-06 (a panic restore with no id restores
the account data of the snapshot it chose). CORE-01 and CORE-07 are in test_game_probe_linux."""
from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

from nms_save_vault.core import api, platform, vaultmove
import importlib

from nms_save_vault.core.liveops import panic, recovery
from nms_save_vault.core.store import versionstore
from nms_save_vault.core.testing import obfuscated

execute = importlib.import_module("nms_save_vault.core.liveops.execute")

from .test_core_api_owners import (MINE, OTHER, PLAYER_GX, PLAYER_ST, base, layout, owner,
                                   played, readable, save)


# --- CORE-02 -----------------------------------------------------------------------------------


def _xbox(folder, sha="pre", header=b"h"):
    return types.SimpleNamespace(folder=Path(folder), xbox=types.SimpleNamespace(
        pre_index_sha256=sha, new_header_raw=header), steam=None)


def test_one_xbox_plan_shared_by_two_slots_is_done_once(tmp_path):
    shared_a, shared_b = _xbox(tmp_path), _xbox(tmp_path)
    shared_b.xbox = shared_a.xbox
    other = _xbox(tmp_path / "other")
    steam = types.SimpleNamespace(folder=tmp_path, xbox=None, steam=object())
    assert execute.once_per_plan([shared_a, steam, shared_b, other]) == [shared_a, steam, other]


def test_recovery_finishes_an_xbox_write_only_when_its_new_blobs_are_on_disk(tmp_path):
    import hashlib
    d = tmp_path / "DIR"
    d.mkdir()
    (d / "data").write_bytes(b"D")
    (d / "meta").write_bytes(b"M")
    blob = types.SimpleNamespace(dir_name="DIR", data_name="data", meta_name="meta",
                                 data_sha256=hashlib.sha256(b"D").hexdigest(),
                                 meta_sha256=hashlib.sha256(b"M").hexdigest())
    plan = types.SimpleNamespace(folder=tmp_path, blobs=(blob,))
    assert recovery._blobs_written(plan)
    (d / "meta").write_bytes(b"torn")
    assert not recovery._blobs_written(plan)
    (d / "meta").unlink()
    assert not recovery._blobs_written(plan)


# --- CORE-03 -----------------------------------------------------------------------------------


def test_a_source_run_s_settings_follow_the_default_vault_too(tmp_path, monkeypatch):
    """On Linux and macOS (and a source run on Windows) NMS Save Vault's state.json is this
    process's own path too: it was left out, and NMS Save Vault opened the old folder."""
    env = {"APPDATA": str(tmp_path / "Roaming"), "LOCALAPPDATA": str(tmp_path / "Local"),
           "XDG_CONFIG_HOME": str(tmp_path / "xdg")}
    monkeypatch.delenv("NMSVAULT_PORTABLE_ROOT", raising=False)
    host = platform.Host(platform.current_system(), tmp_path / "home", env)
    settings = platform.user_config_dir(host) / "state.json"
    settings.parent.mkdir(parents=True)
    from nms_save_vault.core import state
    monkeypatch.setattr(state, "default_state_path", lambda: settings)   # this process's own
    settings.write_text(json.dumps({"vault": None, "sources": []}), encoding="utf-8")
    default, dest = tmp_path / "_SaveVault", tmp_path / "moved"
    assert vaultmove.repoint_settings(default, dest, host, default=default) == [settings]
    assert json.loads(settings.read_text(encoding="utf-8"))["vault"] == str(dest)


def test_a_kit_on_the_default_vault_is_found_and_follows_a_move(tmp_path, monkeypatch):
    """A kit keeps its state.json beside the program, where no other app looks; with no vault
    chosen it wrote no pointer, so a move of the default vault by NMS Savecraft left it on the
    old folder (REVIEW_CORE CORE-03, Linux and macOS kits). Now the pointer names it."""
    from nms_save_vault.core import state
    kit = tmp_path / "kit"
    kit.mkdir()
    monkeypatch.setenv("NMSVAULT_PORTABLE_ROOT", str(kit))
    for var, sub in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local"), ("XDG_CONFIG_HOME", "xdg")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    assert not state.development_run()
    state.save(state.AppState())                                # the default vault: "vault" null
    pointer = json.loads(state.pointer_path().read_text(encoding="utf-8"))
    assert pointer == {"vault": None, "state": str(kit / "state.json")}
    assert state.chosen_vault() is None                         # null names no vault: the default
    monkeypatch.delenv("NMSVAULT_PORTABLE_ROOT")                # now NMS Savecraft moves it
    default, dest = tmp_path / "_SaveVault", tmp_path / "moved"
    changed = vaultmove.repoint_settings(default, dest, default=default)
    assert kit / "state.json" in changed
    assert json.loads((kit / "state.json").read_text(encoding="utf-8"))["vault"] == str(dest)
    dest.mkdir()
    assert state.chosen_vault() == dest                        # the pointer follows too


# --- CORE-04 -----------------------------------------------------------------------------------


def test_gog_prefers_the_gog_player_s_owner():
    gx = {"UID": "3003", "LID": "G3", "USN": "gog", "PTK": "GX"}
    target = save(base("HomePlanetBase", MINE), base("HomePlanetBase", MINE),
                  base("FreighterBase", gx))
    assert owner(readable(api.rehomed(layout(), target, platform="gog")))["UID"] == "3003"


def test_rehomed_into_a_save_with_no_base_takes_the_player_record_s_owner():
    target = played(PLAYER_GX, settlements=(("G-1", 40),))
    got = owner(readable(api.rehomed(layout(), target, platform="gog")))
    assert (got["UID"], got["LID"], got["PTK"]) == (PLAYER_GX["UID"], "G-1", "GX")
    steam = played(PLAYER_ST)
    assert owner(readable(api.rehomed(layout(), steam, platform="steam")))["LID"] == \
        PLAYER_ST["UID"]
    with pytest.raises(api.EditRefused, match="no base of its player"):
        api.rehomed(layout(), save(base("ExternalPlanetBase", OTHER)), platform="steam")


# --- CORE-05 -----------------------------------------------------------------------------------


def test_a_capture_tries_again_while_thinning_keeps_removing_its_copies(monkeypatch):
    calls = {"n": 0}

    def once(self, folder, **kw):
        calls["n"] += 1
        if calls["n"] < versionstore.THINNED_TRIES:
            raise versionstore._Thinned("abc", "thinned")
        return "entry"
    monkeypatch.setattr(versionstore.VersionStore, "_add_once", once)
    store = versionstore.VersionStore.__new__(versionstore.VersionStore)
    assert store._add(Path(".")) == "entry"
    calls["n"] = -10
    with pytest.raises(versionstore._Thinned):
        store._add(Path("."))


# --- CORE-06 -----------------------------------------------------------------------------------


def test_a_panic_restore_with_no_id_restores_the_account_data_of_the_one_it_chose(monkeypatch):
    seen = {}
    plan = types.SimpleNamespace(blocked=(), restores="full-steam-20261201")
    monkeypatch.setattr(panic, "plan_panic_restore", lambda *a, **k: plan)
    monkeypatch.setattr(panic, "follow_account_data",
                        lambda ctx, account, sid: seen.setdefault("follow", sid) and "op-f")
    monkeypatch.setattr(panic, "execute", lambda *a, **k: types.SimpleNamespace(status="done"))
    monkeypatch.setattr(panic, "_restore_accountdata",
                        lambda ctx, p, account, sid, op_id: seen.setdefault("restore", sid))
    panic.panic_restore(object(), object(), None, restore_accountdata=True)
    assert seen == {"follow": "full-steam-20261201", "restore": "full-steam-20261201"}


def test_the_test_helpers_are_obfuscated_saves():
    assert isinstance(obfuscated({"Name": "x"}), dict)


# --- CORE-22 -----------------------------------------------------------------------------------


def test_a_negative_game_version_is_refused_by_the_convert_not_crashed_on():
    import struct as _struct

    from nms_save_vault.core import formats
    from nms_save_vault.core.liveops import convert

    from .test_liveops_convert import TS, _data, _steam_plain
    data = _data()
    plain = _steam_plain(data)
    _struct.pack_into("<i", plain, formats.OFF_BASE_VERSION, -5)
    with pytest.raises(convert.ConvertUnsupported) as err:
        convert.steam_to_xbox(bytes(plain), data, TS)
    assert err.value.reason == "base_version"


def test_game_too_old_names_gog_for_gog_s_folder():
    from nms_save_vault.core import formats
    rt = types.SimpleNamespace(target=types.SimpleNamespace(
        platform="steam", account_key=formats.GOG_ACCOUNT_DIR))
    assert "GOG" in execute._cross_text("GAME_TOO_OLD", rt)
    rt.target.account_key = "st_76561190000000001"
    assert "Steam" in execute._cross_text("GAME_TOO_OLD", rt)


def test_steam_on_macos_is_looked_for_in_application_support(tmp_path):
    from nms_save_vault.core.liveops import steamcloud
    host = platform.Host(platform.MACOS, tmp_path, {})
    assert tmp_path / "Library" / "Application Support" / "Steam" in \
        steamcloud.steam_install_roots(host)
    assert not [r for r in steamcloud.steam_install_roots(platform.Host(platform.LINUX, tmp_path,
                                                                        {})) if "Library" in r.parts]
