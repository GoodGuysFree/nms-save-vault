"""The suite's write guard (conftest): no test reads this machine's config, and a test that
writes under the real user folders fails - %LOCALAPPDATA%, %APPDATA% and the folders
NMSVAULT_TEST_PROTECTED names are strictly read-only."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

from nms_save_vault.core import platform as host_platform
from nms_save_vault.core import state as appstate

from . import conftest

REAL_LOCAL = conftest._REAL_ENV["LOCALAPPDATA"]
REAL_ROAMING = conftest._REAL_ENV["APPDATA"]
needs_windows_folders = pytest.mark.skipif(not (REAL_LOCAL and REAL_ROAMING),
                                           reason="no %LOCALAPPDATA% / %APPDATA% here")


def test_the_user_folders_are_temp_folders(tmp_path_factory):
    base = tmp_path_factory.getbasetemp().resolve()
    for folder in (appstate.default_state_path(), host_platform.user_config_dir(),
                   host_platform.user_data_dir(), host_platform.user_cache_dir()):
        assert base in Path(folder).resolve().parents, folder


@needs_windows_folders
@pytest.mark.parametrize("event, args", [
    ("open", ("{local}/NMSSaveVault/state.json", "w", 0)),
    ("open", ("{local}/NMSSaveVault/log.txt", "a", 0)),
    ("open", ("{local}/NMSSaveVault/x", None, os.O_WRONLY | os.O_CREAT)),
    ("os.rename", ("{local}/NMSSaveVault/a.tmp", "{local}/NMSSaveVault/state.json", -1, -1)),
    ("os.remove", ("{roaming}/HelloGames/NMS/st_76561198000000001/save.hg", -1)),
    ("os.mkdir", ("{roaming}/HelloGames/NMS/_SaveVault/organizer", 0o777, -1)),
    ("shutil.copyfile", ("{tmp}/a", "{roaming}/HelloGames/NMS/save2.hg")),
    ("os.utime", ("{roaming}/HelloGames/NMS/save2.hg", None, None, -1)),
])
def test_a_write_under_the_real_folders_is_caught(event, args):
    names = {"local": REAL_LOCAL, "roaming": REAL_ROAMING, "tmp": tempfile.gettempdir()}
    real = tuple(a.format(**names) if isinstance(a, str) else a for a in args)
    assert conftest.real_write_target(event, real)


@needs_windows_folders
@pytest.mark.parametrize("prefix", ["\\\\?\\", "\\\\.\\", "//?/"])
@pytest.mark.parametrize("event, tail, extra", [
    ("os.mkdir", ("HelloGames", "NMS", "_SaveVault", "store", "tmp"), (0o777, -1)),
    ("open", ("HelloGames", "NMS", "_SaveVault", "store", "tmp", "probe.1.part"), ("wb", 0)),
    ("os.remove", ("HelloGames", "NMS", "_SaveVault", "store", "tmp", "probe.1.part"), (-1,)),
])
def test_a_long_path_under_the_real_folders_is_caught_too(prefix, event, tail, extra):
    """The store opens its files by their long-path names (``safety.long_path``): a write by
    such a name is under the real folders all the same. Savecraft's guard, the same as this
    one, let a store probe through so (2026-11-20)."""
    target = prefix + os.path.join(REAL_ROAMING, *tail)
    assert conftest.real_write_target(event, (target, *extra))


@needs_windows_folders
@pytest.mark.parametrize("event, args", [
    ("open", ("{local}/NMSSaveVault/state.json", "r", 0)),          # reading is fine
    ("open", ("{local}/NMSSaveVault/state.json", "rb", 0)),
    ("open", ("{local}/NMSSaveVault/state.json", None, os.O_RDONLY)),
    ("open", ("{tmp}/pytest-of-x/state.json", "w", 0)),             # tmp_path is allowed
    ("open", ("{roaming}/uv/python/lib/__pycache__/x.cpython-312.pyc", "wb", 0)),
    ("os.mkdir", ("C:/somewhere/else", 0o777, -1)),
    ("os.rename", ("{tmp}/a", "{tmp}/b", -1, -1)),
    ("shutil.copyfile", ("{roaming}/HelloGames/NMS/save2.hg", "{tmp}/copy.hg")),  # a copy out
])
def test_reads_and_temp_writes_pass(event, args):
    names = {"local": REAL_LOCAL, "roaming": REAL_ROAMING, "tmp": tempfile.gettempdir()}
    real = tuple(a.format(**names) if isinstance(a, str) else a for a in args)
    assert conftest.real_write_target(event, real) is None


@needs_windows_folders
def test_a_write_under_the_real_folders_is_refused_before_it_happens():
    """End to end without writing anything: the audit event open() raises refuses it."""
    target = os.path.join(REAL_LOCAL, "NMSSaveVault", "state.json")
    with pytest.raises(PermissionError):
        sys.audit("open", target, "w", 0)
    hits = conftest.take_violations()
    assert len(hits) == 1 and hits[0].startswith("open: ")


@pytest.mark.parametrize("parts", [
    (".local", "share", "Steam", "steamapps", "compatdata", "275850", "pfx", "x.hg"),
    (".config", "NMSSaveVault", "state.json"),
    (".cache", "NMSSaveVault", "scan-cache.json"),
    ("Library", "Application Support", "HelloGames", "NMS", "save.hg"),
    (".steam", "steam", "steamapps", "compatdata", "275850", "x.hg"),
    (".var", "app", "com.valvesoftware.Steam", "x.hg"),
])
def test_the_posix_user_folders_are_guarded_too(parts):
    target = str(conftest._REAL_HOME.joinpath(*parts))
    assert conftest.real_write_target("open", (target, "wb", 0))


def test_bytecode_caches_are_not_writes_to_guard():
    pyc = conftest._REAL_HOME / ".local" / "share" / "uv" / "python" / "__pycache__"
    assert conftest.real_write_target("os.mkdir", (str(pyc), 0o777, -1)) is None


def test_home_points_at_a_temp_folder(tmp_path_factory):
    base = tmp_path_factory.getbasetemp().resolve()
    assert base in Path(os.environ["HOME"]).resolve().parents


def test_a_try_outside_any_test_is_kept_for_the_end_of_the_session():
    """A session fixture's setup writes between tests: that is reported, never dropped."""
    conftest._VIOLATIONS.append("open: somewhere real")
    conftest.start_test()
    try:
        assert "open: somewhere real" in conftest._UNATTRIBUTED
        assert "open: somewhere real" in conftest.session_violations()
    finally:
        conftest._UNATTRIBUTED.remove("open: somewhere real")
