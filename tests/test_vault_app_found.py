"""api.vault_app_found: whether NMS Save Vault is set up on this machine, for an app sharing
the vault (NMS Savecraft's notice that the Vault was not told of a change; GGF 2026-12-12)."""
from __future__ import annotations

import json

import pytest

from nms_save_vault.core import api, state


@pytest.fixture
def machine(tmp_path, monkeypatch):
    for var, sub in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local"), ("XDG_CONFIG_HOME", "xdg")):
        monkeypatch.setenv(var, str(tmp_path / sub))
    monkeypatch.delenv("NMSVAULT_PORTABLE_ROOT", raising=False)
    own = tmp_path / "this-process" / "state.json"
    monkeypatch.setattr(state, "default_state_path", lambda: own)
    return tmp_path


def test_nothing_of_the_vault_here_is_false(machine):
    assert api.vault_app_found() is False


def test_the_pointer_says_it_is_set_up(machine):
    pointer = state.pointer_path()
    pointer.parent.mkdir(parents=True)
    pointer.write_text(json.dumps({"vault": None, "state": "x"}), encoding="utf-8")
    assert api.vault_app_found() is True


def test_its_own_state_json_says_so_another_app_s_does_not(machine):
    settings = state.state_candidates()[-1]          # the per-user config folder's
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(json.dumps({"vault": "elsewhere"}), encoding="utf-8")
    assert api.vault_app_found() is False             # no "sources": not NMS Save Vault's
    settings.write_text(json.dumps({"vault": None, "sources": []}), encoding="utf-8")
    assert api.vault_app_found() is True
