"""The asset storage in the vault (NMS Savecraft's parked items, GGF 2026-12-06): a folder the
parking app writes one file per item into, under the storage's lock; dated copies of it kept in
the vault by every full backup, only when it changed; an older copy put back with the storage as
it was kept first; a summary for NMS Save Vault's live view."""
from __future__ import annotations

import os
import threading
import zipfile

import pytest

from nms_save_vault.core import api, appinfo, storage

from .store_helpers import new_vault, steam_live


@pytest.fixture
def as_savecraft():
    previous = appinfo.set_app("nms-savecraft", "0.1.0")
    yield
    appinfo.set_app(previous.name, previous.version)


def park(root, name, text):
    """What the parking app does: write under a temporary name, rename, inside the lock."""
    folder = api.storage_dir(root)
    with api.storage_lock(root):
        part = folder / f"{name}.part"
        part.write_text(text, encoding="utf-8")
        os.replace(part, folder / name)
    return folder / name


def contents(root):
    folder = root / storage.STORAGE_DIR
    return {p.name: p.read_text(encoding="utf-8") for p in folder.iterdir()}


# --- where -------------------------------------------------------------------------------------------


def test_the_storage_is_a_folder_of_a_vault_and_only_of_a_vault(tmp_path):
    with pytest.raises(api.StoreUnavailable):
        api.storage_dir(tmp_path / "nothing-here")
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(api.StoreNotUpgraded):            # never makes a folder a vault-to-be
        api.storage_dir(plain)
    assert list(plain.iterdir()) == []
    root = new_vault(tmp_path)
    assert api.storage_dir(root, create=False) == root / "asset-storage"
    assert not (root / "asset-storage").exists()
    assert api.storage_dir(root).is_dir()


def test_the_summary_counts_items_and_says_when_the_storage_last_changed(tmp_path):
    root = new_vault(tmp_path)
    assert api.storage_summary(root) == (0, None)
    park(root, "a.json", "{}")
    park(root, "b.json", "{}")
    folder = root / "asset-storage"
    (folder / "c.json.part").write_text("half", encoding="utf-8")   # a write under way
    (folder / ".hidden.json").write_text("{}", encoding="utf-8")
    old = 1_700_000_000_000_000_000
    for p in (*folder.iterdir(), folder):
        os.utime(p, ns=(old, old))
    count, last = api.storage_summary(root)
    assert count == 2 and last.timestamp() == pytest.approx(old / 1e9)
    (folder / "b.json").unlink()                         # taking an item out is a change too
    count, last = api.storage_summary(root)
    assert count == 1 and last.timestamp() > old / 1e9 + 1


def test_parking_an_item_changes_the_vault_stamp(tmp_path):
    root = new_vault(tmp_path)
    before = api.vault_stamp(root)
    park(root, "a.json", "{}")
    assert api.vault_stamp(root) != before


# --- copies ------------------------------------------------------------------------------------------


def test_a_copy_is_made_only_when_the_storage_changed_and_each_file_is_kept_once(tmp_path):
    root = new_vault(tmp_path)
    assert api.copy_storage(root) is None                # nothing parked, never was
    park(root, "a.json", '{"ship": 1}')
    park(root, "b.json", '{"ship": 1}')                  # same bytes: one object
    first = api.copy_storage(root, label="mine")
    assert (first.items, first.label, first.why) == (2, "mine", "backup")
    assert first.app.startswith("nms-save-vault ")
    assert api.copy_storage(root) is None                # unchanged
    park(root, "a.json", '{"ship": 2}')
    second = api.copy_storage(root)
    assert [c.id for c in api.storage_copies(root)] == [second.id, first.id]
    objects = [p for p in (root / "asset-storage-history" / "objects").rglob("*") if p.is_file()]
    assert len(objects) == 2


def test_emptying_the_storage_is_kept_as_a_copy_too(tmp_path):
    root = new_vault(tmp_path)
    park(root, "a.json", "{}").unlink()
    assert api.copy_storage(root) is None
    park(root, "a.json", "{}")
    api.copy_storage(root)
    (root / "asset-storage" / "a.json").unlink()
    empty = api.copy_storage(root)
    assert empty is not None and empty.items == 0


def test_a_copy_waits_for_the_parking_app_and_gives_up_busy(tmp_path):
    root = new_vault(tmp_path)
    park(root, "a.json", "{}")
    held, done = threading.Event(), threading.Event()

    def hold():
        with api.storage_lock(root):
            held.set()
            done.wait(10)
    t = threading.Thread(target=hold)
    t.start()
    try:
        held.wait(5)
        with pytest.raises(api.StorageBusy):
            storage.make_copy(root, timeout=0.2)
        with pytest.raises(api.StorageBusy):
            storage.restore(root, "20260101-000000", timeout=0.2)
    finally:
        done.set()
        t.join()
    assert api.storage_copies(root) == []


# --- restore -----------------------------------------------------------------------------------------


def test_an_older_copy_is_put_back_and_the_storage_as_it_was_kept_first(tmp_path):
    root = new_vault(tmp_path)
    a = park(root, "a.json", "A1")
    park(root, "b.json", "B1")
    old = 1_700_000_000_000_000_000
    os.utime(a, ns=(old, old))
    first = api.copy_storage(root)
    park(root, "a.json", "A2")
    park(root, "c.json", "C2")
    (root / "asset-storage" / "b.json").unlink()
    done = api.restore_storage(root, first.id)
    assert contents(root) == {"a.json": "A1", "b.json": "B1"}
    assert a.stat().st_mtime_ns == old
    assert (done.restored, done.written, done.removed) == (first.id, 2, 1)
    before = next(c for c in api.storage_copies(root) if c.id == done.before)
    assert before.why == "restore" and {f.name for f in before.files} == {"a.json", "c.json"}
    api.restore_storage(root, done.before)              # and back: the restore is undone
    assert contents(root) == {"a.json": "A2", "c.json": "C2"}


def test_putting_back_what_the_last_copy_holds_makes_no_new_copy(tmp_path):
    root = new_vault(tmp_path)
    park(root, "a.json", "A1")
    first = api.copy_storage(root)
    done = api.restore_storage(root, first.id)
    assert (done.before, done.written, done.removed) == (None, 0, 0)
    assert len(api.storage_copies(root)) == 1


def test_a_damaged_copy_changes_nothing(tmp_path):
    root = new_vault(tmp_path)
    park(root, "a.json", "A1")
    first = api.copy_storage(root)
    park(root, "a.json", "A2")
    sha = first.files[0].sha256
    (root / "asset-storage-history" / "objects" / sha[:2] / sha).write_text("rot", "utf-8")
    with pytest.raises(api.StorageError, match="damaged"):
        api.restore_storage(root, first.id)
    assert contents(root) == {"a.json": "A2"} and len(api.storage_copies(root)) == 1


def test_only_a_copy_of_the_storage_can_be_put_back(tmp_path):
    root = new_vault(tmp_path)
    park(root, "a.json", "A1")
    for bad in ("../x", "20260101-000000", ""):
        with pytest.raises(api.StorageError):
            api.restore_storage(root, bad)
    record = root / "asset-storage-history" / "copies" / "20260101-000000.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    sha = "0" * 64
    record.write_text('{"format": 1, "made": "2026-01-01T00:00:00Z", "files": '
                      '{"../evil.json": {"size": 1, "sha256": "%s", "mtime_ns": 0}}}' % sha,
                      encoding="utf-8")
    with pytest.raises(api.StorageError):
        api.restore_storage(root, "20260101-000000")
    assert api.storage_copies(root) == []               # the bad record is not a copy
    assert not (root / "evil.json").exists()


# --- full backups and the zip --------------------------------------------------------------------


def test_a_full_backup_copies_the_storage_last_unless_told_not_to(tmp_path, as_savecraft):
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    assert [d.storage for d in api.back_up_live(root, [live])] == [False]   # no storage yet
    park(root, "a.json", "A1")
    done = api.back_up_live(root, [live], label="before Savecraft")
    assert [d.storage for d in done] == [False, True]
    copy = api.storage_copies(root)[0]
    assert (done[1].entry_id, done[1].folder, copy.label) == (
        copy.id, root / "asset-storage", "before Savecraft")
    again = api.back_up_live(root, [live])[-1]
    assert (again.entry_id, again.skipped, again.error) == (None, storage.SKIP_SAME, "")
    park(root, "a.json", "A2")
    assert [d.storage for d in api.back_up_live(root, [live], include_storage=False)] == [False]
    assert len(api.storage_copies(root)) == 1


def test_the_zip_holds_the_storage_unless_told_not_to(tmp_path):
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    park(root, "a.json", "A1")
    made = api.zip_live_folders([live], tmp_path / "one.zip", vault_root=root)
    assert made.folders[-1] == "Storage"
    with zipfile.ZipFile(made.path) as z:
        assert z.read("Storage/a.json") == b"A1"
    made = api.zip_live_folders([live], tmp_path / "two.zip", vault_root=root,
                                include_storage=False)
    assert "Storage" not in made.folders
    with zipfile.ZipFile(made.path) as z:
        assert not any(n.startswith("Storage/") for n in z.namelist())


def test_the_vault_never_reads_the_storage_as_saves(tmp_path, as_savecraft):
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    api.back_up_live(root, [live])
    entries = [e.id for e in api.open_vault(root, live_roots=()).entries()]
    thin = api.plan_thin(root)
    park(root, "a.json", "{}")
    api.copy_storage(root)
    assert [e.id for e in api.open_vault(root, live_roots=()).entries()] == entries
    after = api.plan_thin(root)
    assert (after.entries, after.bytes, after.candidates) == (thin.entries, thin.bytes,
                                                              thin.candidates)
