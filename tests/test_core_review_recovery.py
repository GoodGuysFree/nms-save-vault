"""The core review of 2026-11-28 (baseline 7f498a8): what it found in the crash safety of
restores and vault copies, each proven here before it was fixed (GGF 2026-11-28: "prove each
claim the reviewers make before fixing").

All on synthetic Steam folders in a temp sandbox; the cut-offs are SimulatedCrash, which no
``except Exception`` catches, as a power-out would not let anything run."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from nms_save_vault import cli
from nms_save_vault.core import formats
from nms_save_vault.core import operations as ops
from nms_save_vault.core import safety
from nms_save_vault.core import store as vstore
from nms_save_vault.core.catalog import Vault
from nms_save_vault.core.liveops import SimulatedCrash, account, classic, panic, recovery
from nms_save_vault.core.liveops import opjournal as jr
from nms_save_vault.core.liveops.planner import recovery_pending

from .conftest import steam_save

DATA, META = formats.ACCOUNT_DATA_NAME, formats.ACCOUNT_META_NAME


def _vault(tmp_path: Path) -> Vault:
    vault = Vault(tmp_path / "vault")
    vault.ensure()
    vstore.create_store(vault.root)
    return vault


def _steam_account(parent: Path, name: str, account_bytes: bytes) -> Path:
    live = parent / name
    for slot in (1, 2):
        steam_save(live, slot, 0, f"{name} run {slot}", 3600 * slot, 0x1000 + slot,
                   1_700_000_000 + slot)
    (live / DATA).write_bytes(account_bytes)
    (live / META).write_bytes(account_bytes[::-1])
    return live


def _account_files(live: Path) -> dict[str, bytes]:
    return {n: (live / n).read_bytes() for n in (DATA, META) if (live / n).is_file()}


@pytest.fixture
def two(tmp_path):
    """Accounts A and B, and a vault with a full backup of A."""
    a = _steam_account(tmp_path, "st_1", b"account A")
    b = _steam_account(tmp_path, "st_2", b"account B")
    vault = _vault(tmp_path)
    backup = ops.create_full_backup(vault, a, include_cache=False)
    return a, b, vault, backup


def _ctx(vault, live):
    ctx, _ref = classic.open_context(vault, live)
    return ctx


def _followers(vault, live):
    return [r for r in jr.read_ops(_ctx(vault, live)).values() if account.is_follower(r)]


def _cut_on(monkeypatch, target, name, why):
    def cut(*a, **k):
        raise SimulatedCrash(why)
    monkeypatch.setattr(target, name, cut)


# --- C1: a follower recovery cannot settle by itself is the owner's, never hidden -----------

def test_a_cut_off_account_restore_that_changed_since_is_offered_not_hidden(two, monkeypatch):
    """Cut between accountdata.hg and mf_accountdata.hg, then the game rewrote accountdata.hg:
    recovery can neither finish nor put it back. It was skipped, yet it refused every later
    move on the account ("Resolve it first") with nothing to resolve."""
    a, b, vault, backup = two
    real = safety.atomic_write_bytes

    def write(path, data, *args, **kwargs):
        if Path(path).name == META and Path(path).parent == b:
            raise SimulatedCrash("between the two account files")
        return real(path, data, *args, **kwargs)
    monkeypatch.setattr(safety, "atomic_write_bytes", write)
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(safety, "atomic_write_bytes", real)
    (b / DATA).write_bytes(b"the game wrote this since")

    ctx = _ctx(vault, b)
    items = recovery.pending_recovery(ctx)
    (item,) = [i for i in items if i.kind == account.RESTORE_KIND]
    assert "leave" in item.choices
    assert recovery.resolve_recovery(ctx, item.op_id, "leave").status in ("left", "done", "rolled_back")
    _ctx_b = _ctx(vault, b)
    from nms_save_vault.core.organizer.model import LiveRef
    assert recovery_pending(_ctx_b, [LiveRef("steam", b.name)]) is None


# --- C2: a follower's restore is the one of its own folder -----------------------------------

def test_a_follower_is_never_settled_by_another_folders_restore(two, monkeypatch):
    """B's restore is cut off after its account data was journaled and before it began; a
    later restore of A goes through. B's account data must not be rolled back by it."""
    a, b, vault, backup = two
    own = _account_files(b)
    real_run = classic._run
    _cut_on(monkeypatch, classic, "_run", "before the restore began")
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(classic, "_run", real_run)
    ops.restore_full(vault, backup, a, allow_game_running=True)

    recovery.pending_recovery(_ctx(vault, b))
    assert _account_files(b) == own
    assert all(not r.open for r in _followers(vault, b))


# --- C3: a roll-back recovery finishes never overwrites account data that changed since -------

def test_a_roll_back_finished_by_recovery_keeps_account_data_that_changed_since(two,
                                                                                monkeypatch):
    a, b, vault, backup = two
    _cut_on(monkeypatch, panic, "write_account_files", "after the slots")
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(panic, "write_account_files", _real_write_account_files)
    (b / DATA).write_bytes(b"newer, the game wrote it")

    ctx = _ctx(vault, b)
    recovery.pending_recovery(ctx)
    assert (b / DATA).read_bytes() == b"newer, the game wrote it"
    said = recovery.take_settled(ctx)
    assert any("left as it is" in s for s in said)
    assert not any("It was finished now" in s for s in said)


_real_write_account_files = panic.write_account_files


def test_a_roll_back_finished_by_recovery_still_goes_through_when_nothing_changed(two,
                                                                                  monkeypatch):
    a, b, vault, backup = two
    _cut_on(monkeypatch, panic, "write_account_files", "after the slots")
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(panic, "write_account_files", _real_write_account_files)
    recovery.pending_recovery(_ctx(vault, b))
    assert _account_files(b) == _account_files(a)


# --- C5: recovery never settles the follower of a restore that is still running --------------

def test_recovery_during_a_restore_leaves_its_follower_to_it(two, monkeypatch):
    a, b, vault, backup = two
    real_run = classic._run
    seen = []

    def run(ctx, *args, **kwargs):          # another window's recovery, before the lead begins
        seen.append(recovery.pending_recovery(_ctx(vault, b)))
        return real_run(ctx, *args, **kwargs)
    monkeypatch.setattr(classic, "_run", run)
    ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    assert seen == [[]]
    assert _account_files(b) == _account_files(a)
    (rec,) = _followers(vault, b)
    assert rec.status == "done"
    assert recovery.take_settled(_ctx(vault, b)) == []


# --- C6: a failure while settling a follower never escapes recovery --------------------------

def test_an_error_settling_a_follower_does_not_break_recovery(two, monkeypatch):
    from nms_save_vault.core.store.errors import StoreError
    a, b, vault, backup = two
    _cut_on(monkeypatch, panic, "write_account_files", "after the slots")
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(panic, "write_account_files", _real_write_account_files)

    def broken(*a, **k):
        raise StoreError("the backup cannot be read")
    monkeypatch.setattr(account, "settle_follower", broken)
    assert recovery.pending_recovery(_ctx(vault, b)) == []      # no exception


# --- C8: a roll-back with nothing to write is not said to be finished ------------------------

def test_a_roll_back_whose_backup_has_no_account_data_is_not_said_finished(two, monkeypatch):
    a, b, vault, backup = two
    own = _account_files(b)
    _cut_on(monkeypatch, panic, "write_account_files", "after the slots")
    with pytest.raises(SimulatedCrash):
        ops.restore_full(vault, backup, b, allow_game_running=True, restore_accountdata=True)
    monkeypatch.setattr(panic, "write_account_files", _real_write_account_files)
    monkeypatch.setattr(panic, "account_files", lambda ctx, entry_id: {})   # thinned since

    ctx = _ctx(vault, b)
    recovery.pending_recovery(ctx)
    assert _account_files(b) == own
    said = " ".join(recovery.take_settled(ctx))
    assert "It was finished now" not in said and "Nothing was changed" in said


# --- C12: the command line's whole-folder restore journals its account data too --------------

def test_the_cli_panic_restore_cut_before_the_account_data_is_finished_at_the_next_start(
        two, monkeypatch):
    a, b, vault, backup = two
    _cut_on(monkeypatch, panic, "write_account_files", "after the slots")
    monkeypatch.setattr(panic, "_restore_accountdata", lambda *a, **k: (_ for _ in ()).throw(
        SimulatedCrash("after the slots")))
    with pytest.raises(SimulatedCrash):
        cli.main(["panic-restore", backup.id, "--with-accountdata", "--yes", "--force",
                  "--confirm", "ACCOUNTDATA_ROLLBACK", "--live", str(b),
                  "--vault", str(vault.root)])
    monkeypatch.setattr(panic, "write_account_files", _real_write_account_files)
    recovery.pending_recovery(_ctx(vault, b))
    assert _account_files(b) == _account_files(a)


# --- C9 and C4: the incomplete marker of an old-layout vault copy --------------------------------

def _old_vault(tmp_path: Path) -> Vault:
    vault = Vault(tmp_path / "old-vault")
    vault.ensure()
    return vault


def test_a_cut_off_copy_that_could_not_be_removed_keeps_its_marker(tmp_path, monkeypatch):
    a = _steam_account(tmp_path, "st_1", b"account A")
    vault = _old_vault(tmp_path)

    def bad(*args, **kwargs):
        raise OSError("the copy failed")
    monkeypatch.setattr(ops, "_verify_copy", bad)
    monkeypatch.setattr(ops, "_remove_partial", lambda folder: None)   # it cannot be removed
    with pytest.raises(OSError):
        ops.create_full_backup(vault, a, include_cache=False)
    left = [p for p in (vault.root / "backups").iterdir() if p.is_dir()]
    assert left, "the folder stays (it could not be removed)"
    assert all((p.parent / (p.name + ops.INCOMPLETE)).is_file() for p in left)


def test_opening_the_vault_never_removes_a_copy_another_program_is_still_making(tmp_path,
                                                                               monkeypatch):
    """The copy is made outside the vault lock; a start of the app (or another app) while
    the command line copies must not delete the folder under it."""
    import subprocess
    import sys
    vault = _old_vault(tmp_path)
    folder = vault.root / "backups" / "full-steam-20261128-000000"
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        real = ops.os.getpid
        monkeypatch.setattr(ops.os, "getpid", lambda: child.pid)
        ops._mark_incomplete(folder)
        monkeypatch.setattr(ops.os, "getpid", real)
        folder.mkdir()
        (folder / "save.hg").write_bytes(b"half")
        assert ops.incomplete_notice(vault.root) == ""
        assert folder.is_dir()
    finally:
        child.kill()
        child.wait()
    assert "full-steam-20261128-000000" in ops.incomplete_notice(vault.root)   # it died
    assert not folder.exists()


def test_an_old_marker_with_no_writer_named_is_still_removed(tmp_path):
    vault = _old_vault(tmp_path)
    folder = vault.root / "backups" / "full-steam-20261128-000001"
    folder.mkdir(parents=True)
    (folder.parent / (folder.name + ops.INCOMPLETE)).write_bytes(b"")     # 0.6.0's marker
    assert "full-steam-20261128-000001" in ops.incomplete_notice(vault.root)
    assert not folder.exists()


def test_the_marker_names_its_writer(tmp_path):
    vault = _old_vault(tmp_path)
    folder = vault.root / "backups" / "x"
    ops._mark_incomplete(folder)
    who = json.loads((folder.parent / ("x" + ops.INCOMPLETE)).read_text(encoding="utf-8"))
    assert who["pid"] > 0 and who["machine"] and who["utc"] > 0


# --- C11: a development run is a run from this project's checkout ----------------------------

def test_a_git_tracked_folder_above_the_installed_app_is_not_a_development_checkout(
        tmp_path, monkeypatch):
    from nms_save_vault.core import state
    (tmp_path / "profile" / ".git").mkdir(parents=True)          # a git-tracked user profile
    monkeypatch.setenv("NMSVAULT_PORTABLE_ROOT",
                       str(tmp_path / "profile" / "AppData" / "Local" / "Programs" / "NMSSaveVault"))
    assert not state.development_run()
