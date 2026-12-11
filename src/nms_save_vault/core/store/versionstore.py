"""The version store: ``<vault>/store/`` with its FORMAT file, the vault mode, opening with the
compatibility checks, the sweep of stale temp files, adding entries and reading them back
(D3 2.2, 2.5, 2.6, 2.12).

The store holds no absolute path and no machine name: everything under ``store/`` is named by a
hash or an entry id (D11). Objects are written before and outside the vault lock; only the
manifest commit runs under it, for milliseconds.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from .. import appinfo, catalog, discover, safety, savedir
from ..organizer.model import Platform, store_of
from ..state import AppState
from . import capture
from .capture import CaptureScope
from .damage import DamageRecord, read_damage, write_damage
from .damage import merge as merge_damage
from .errors import (
    Cancelled,
    EntryCorrupt,
    EntryNotFound,
    InsufficientSpace,
    ObjectMissing,
    StoreBusy,
    StoreError,
    StoreNotUpgraded,
    StoreTooNew,
    StoreUnavailable,
)
from .manifest import (
    ENTRY_KINDS,
    MAX_ENTRY_ID,
    EntryKind,
    FileEntry,
    MemberRecord,
    StoreEntry,
    is_entry_id,
)
from .materialize import MaterializeResult, check_destination, files_to_write, write_entry
from .objects import ObjectStore, sha256

log = logging.getLogger(__name__)


#: How many times a capture is taken when thinning keeps removing copies it shared.
THINNED_TRIES = 5


class _Thinned(ObjectMissing):
    """At the commit, an object the new entry names is gone: a thinning removed it after the
    capture found it already kept (nothing was committed; the capture is taken again)."""


VaultMode = Literal["legacy", "upgrading", "store"]
FaultHook = Callable[[str], None]   # tests: raise at a named point to simulate a crash

STORE_DIR = "store"
FORMAT_NAME = "FORMAT"
STORE_FORMAT = "nmsvault-store"
STORE_VERSION = 1
HASH_NAME = "sha256"
FANOUT = 2
INLINE_MAX = 8192
TMP_MAX_AGE = 3600          # own temp files older than this are leftovers, never work in progress
SPACE_MARGIN = 64 * 1024 * 1024
FRESH_SECONDS = 2.0         # a folder time younger than this may hide a same-tick change

OBJECTS, ENTRIES, QUARANTINE, TMP, STATE = "objects", "entries", "quarantine", "tmp", "state"
UPGRADE_JSON = "upgrade.json"

_STORE_ID = re.compile(r"[0-9a-f]{32}")

# Manifests never change once written, so every store this process opens on one vault (the
# Backups tab, the Organizer, an app's reader) shares the ones already parsed: a file is read
# and checked again only when its size or time changed. Keyed by the store folder and the store
# id (a copy of a vault has the same id); the vaults used last are kept.
_Stamp = tuple[int, int]                         # a manifest file's (size, mtime_ns)
_Parsed = dict[str, tuple[_Stamp, StoreEntry | str]]   # file name -> entry, or why it is bad
_PARSED: OrderedDict[tuple[str, str], _Parsed] = OrderedDict()
_PARSED_GUARD = threading.Lock()
_PARSED_VAULTS = 4


DAMAGED_STORE_TEXT = ("The vault's store is damaged: its store/FORMAT file is missing or cannot be read, so "
                      "the vault cannot be opened. Nothing was changed. Put store/FORMAT back from "
                      "a copy of this vault, or restore the vault from a backup; the saves under "
                      "store/objects are untouched.")


def store_root(vault_root: str | Path) -> Path:
    return Path(vault_root) / STORE_DIR


def vault_mode(vault_root: str | Path) -> VaultMode:
    """"upgrading" while ``store/state/upgrade.json`` exists (an upgrade or a rollback runs or
    was interrupted); else "store" when ``store/FORMAT`` exists; else "legacy". No lock."""
    root = safety.long_path(store_root(vault_root))
    if (root / STATE / UPGRADE_JSON).exists():
        return "upgrading"
    if (root / FORMAT_NAME).is_file():
        return "store"
    return "legacy"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(when: datetime) -> str:
    return _aware(when).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _aware(when: datetime) -> datetime:
    return when if when.tzinfo is not None else when.astimezone()   # naive = local time


def _parse_local(text: str) -> datetime:
    """A catalog v1 time (local, naive, ISO seconds)."""
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"not a time: {text!r}") from exc


@dataclass(frozen=True)
class StoreFormat:
    version: int
    read_compat: int
    write_compat: int
    store_id: str
    hash: str
    fanout: int
    inline_max: int
    created_utc: str

    def to_bytes(self) -> bytes:
        body = {"format": STORE_FORMAT, "version": self.version, "read_compat": self.read_compat,
                "write_compat": self.write_compat, "store_id": self.store_id,
                "hash": self.hash, "fanout": self.fanout, "inline_max": self.inline_max,
                "created_utc": self.created_utc}
        return (json.dumps(body, indent=1, sort_keys=True) + "\n").encode("ascii")


def read_format(root: Path) -> StoreFormat:
    """Parse and check ``store/FORMAT``. Raises StoreUnavailable when it cannot be read or is
    malformed, StoreTooNew when reading the store needs a newer app."""
    try:
        d = json.loads((safety.long_path(root) / FORMAT_NAME).read_bytes().decode("ascii"))
    except (OSError, ValueError) as exc:
        raise StoreUnavailable(DAMAGED_STORE_TEXT) from exc
    try:
        if not isinstance(d, dict) or d.get("format") != STORE_FORMAT:
            raise ValueError("not a store FORMAT file")
        ints = {k: d[k] for k in ("version", "read_compat", "write_compat", "fanout", "inline_max")}
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in ints.values()):
            raise ValueError("a number field is not a number")
        if not isinstance(d["store_id"], str) or not _STORE_ID.fullmatch(d["store_id"]):
            raise ValueError("bad store_id")
        if not isinstance(d["hash"], str) or not isinstance(d["created_utc"], str):
            raise ValueError("bad hash or created_utc")
    except (KeyError, ValueError) as exc:
        raise StoreUnavailable(DAMAGED_STORE_TEXT) from exc
    fmt = StoreFormat(d["version"], d["read_compat"], d["write_compat"], d["store_id"], d["hash"],
                      d["fanout"], d["inline_max"], d["created_utc"])
    if fmt.read_compat > STORE_VERSION:
        raise StoreTooNew()
    if fmt.hash != HASH_NAME or fmt.fanout != FANOUT:
        raise StoreTooNew()     # a layout this version does not know, whatever read_compat says
    return fmt


def written_by_newer(vault_root: str | Path) -> bool:
    """A newer app changed the store so that only it may write there now, as
    ``store/FORMAT`` says at this moment. False without a readable store."""
    try:
        fmt = read_format(store_root(vault_root))
    except StoreTooNew:
        return True
    except StoreUnavailable:
        return False
    return fmt.write_compat > STORE_VERSION


def create_store(vault_root: str | Path, *, clock: Callable[[], datetime] = utc_now,
                 record: dict | None = None) -> StoreFormat:
    """Create an empty store: its folders first, FORMAT last, since FORMAT appearing is what
    turns store mode on. The upgrade's commit step (D3 4.1 step 7) and a new vault use it; the
    caller holds the vault lock. Refuses a vault that already has a store."""
    root = safety.long_path(store_root(vault_root))
    if (root / FORMAT_NAME).exists():
        raise StoreUnavailable("The vault already has a version store.")
    created = not root.is_dir()
    for name in (OBJECTS, ENTRIES, QUARANTINE, TMP, STATE):
        (root / name).mkdir(parents=True, exist_ok=True)
    if record is not None:      # migration.json goes in before FORMAT: never a store without it
        from .listing import MIGRATION_JSON

        safety.atomic_write_bytes(
            root / STATE / MIGRATION_JSON,
            json.dumps(record, indent=1, sort_keys=True, ensure_ascii=True).encode("ascii"),
            temp_prefix=".migration.tmp_")
    safety.fsync_dir(root)                    # the folders exist before FORMAT says so
    if created:
        safety.fsync_dir(Path(vault_root))
    fmt = StoreFormat(STORE_VERSION, STORE_VERSION, STORE_VERSION, uuid.uuid4().hex, HASH_NAME,
                      FANOUT, INLINE_MAX, iso_utc(clock()))
    safety.atomic_write_bytes(root / FORMAT_NAME, fmt.to_bytes(), temp_prefix=".FORMAT.tmp_")
    safety.fsync_dir(root)
    return fmt


#: The tests that build old-layout vaults with the real operations turn this off (conftest);
#: the app never does.
NEW_VAULTS_USE_STORE = True
_MANAGED_DIRS = ("backups", "snapshots", "extracts")


def is_new_vault(vault_root: str | Path) -> bool:
    """A vault folder with nothing in it yet: no catalog, no op log, no store, and the managed
    folders absent or empty. Reads only."""
    root = Path(vault_root)
    if vault_mode(root) != "legacy" or store_root(root).exists():
        return False
    if (root / "catalog.json").exists() or (root / "oplog.jsonl").exists():
        return False
    for name in _MANAGED_DIRS:
        try:
            if any((root / name).iterdir()):
                return False
        except FileNotFoundError:
            continue
        except OSError:
            return False
    return True


def start_new_vault(vault_root: str | Path, *,
                    clock: Callable[[], datetime] = utc_now) -> bool:
    """D3 4.1: a vault created by this app starts in store mode - nothing exists yet, so no
    copy-aside. Does nothing (False) for a vault that has anything in it (that one upgrades
    on request) or is in store mode already. The vault folder must exist."""
    root = Path(vault_root)
    if not NEW_VAULTS_USE_STORE or not root.is_dir() or not is_new_vault(root):
        return False
    from ..organizer import store as organizer_store

    lock = safety.exclusive_lock(organizer_store.store_root(root) / organizer_store.LOCK,
                                 timeout=2.0)
    try:
        with lock:
            if not is_new_vault(root):          # another window got here first
                return False
            create_store(root, clock=clock, record={"created_in_store_mode": True})
    except (safety.LockTimeout, RuntimeError):
        return False        # a writer holds the lock (or this thread does): not a first write
    return True


ReadOnlyReason = Literal["too-new", "medium", "no-lock", "asked"]


def folder_identity(folder: str | Path) -> str:
    """Which live folder (not which name): two folders of one name are two folders."""
    import hashlib

    try:
        text = str(Path(folder).resolve())
    except OSError:
        text = str(folder)
    return hashlib.sha1(text.lower().encode("utf-8")).hexdigest()[:12]


class VersionStore:
    """One vault's version store. Open it with :meth:`open` (or :func:`open_store`)."""

    def __init__(self, vault_root: Path, fmt: StoreFormat, *,
                 lock: Callable[[], AbstractContextManager], app_version: str | None = None,
                 clock: Callable[[], datetime], live_roots: Sequence[Path] | None,
                 faults: FaultHook | None, app_state: AppState | None = None) -> None:
        self.vault_root = vault_root
        self.root = store_root(vault_root)
        self._io = safety.long_path(self.root)    # for opening, listing and replacing files
        self.format = fmt
        self.store_id = fmt.store_id
        self.inline_max = fmt.inline_max
        # None: every entry names the app current when it is kept (appinfo.stamp()), so an app
        # named after the store was opened is still the one recorded. A stamp here overrides.
        self._app_override = None if app_version is None else appinfo.checked(app_version)
        self.clock = clock
        # None: discover the live folders on this machine whenever they are needed.
        self._live_roots = None if live_roots is None else tuple(Path(p) for p in live_roots)
        self._app_state = app_state
        self.read_only_reason: ReadOnlyReason | None = None
        self.warnings: list[str] = []
        self._lock = lock
        self._faults = faults
        self.objects = ObjectStore(self.root / OBJECTS, self.root / TMP, self.root / QUARANTINE,
                                   faults=faults)
        self._index: dict[str, StoreEntry] = {}
        self._vids: dict[str, list[tuple[str, int, str]]] = {}   # vid -> (entry, slot, member)
        self._corrupt: dict[str, str] = {}          # manifest file name -> why it is unreadable
        self._unreadable: dict[str, str] = {}       # manifest file name -> its I/O error just now
        self._index_guard = threading.Lock()
        self._entries_seen: int | None = None       # entries/ mtime_ns at the last listing
        self._stamps: dict[str, _Stamp] = {}        # manifest file name -> as it was read
        self._parsed_key = (os.path.normcase(os.path.abspath(self.root)), self.store_id)

    @property
    def app_version(self) -> str:
        """The stamp the next entry kept gets."""
        return self._app_override or appinfo.stamp()

    @property
    def read_only(self) -> bool:
        return self.read_only_reason is not None

    def store_file(self, path: str, data: bytes, mtime_ns: int) -> FileEntry:
        """The record of one captured file: kept inline when at most ``inline_max`` bytes, else
        put as an object (deduplicated and verified)."""
        digest = sha256(data)
        if len(data) <= self.inline_max:
            return FileEntry(path, len(data), digest, mtime_ns, inline=data)
        self.objects.put(data, digest)
        return FileEntry(path, len(data), digest, mtime_ns)

    def file_bytes(self, fe: FileEntry) -> bytes:
        """A file's bytes, verified against its record."""
        if fe.inline is not None:
            return fe.inline
        return self.objects.get(fe.sha256, fe.size)

    # --- reading (no lock: manifests are immutable and appear atomically) ---------------------

    def entries(self) -> list[StoreEntry]:
        """Every readable entry, oldest first. Unreadable manifests are skipped (and logged);
        :attr:`corrupt_manifests` names them."""
        self._refresh()
        with self._index_guard:
            entries = list(self._index.values())
        return sorted(entries, key=lambda e: (e.created_utc, e.id))

    def entry(self, entry_id: str) -> StoreEntry:
        """The entry; EntryNotFound (a StoreError and a KeyError) when there is none, not any
        more (thinned), EntryCorrupt when its manifest is bad."""
        self._refresh()
        if entry_id in self._index:
            return self._index[entry_id]
        if f"{entry_id}.json" in self._corrupt:
            raise EntryCorrupt(f"entry {entry_id}: {self._corrupt[f'{entry_id}.json']}")
        raise EntryNotFound(entry_id)

    def has_entry(self, entry_id: str) -> bool:
        self._refresh()
        return entry_id in self._index

    def read_file(self, entry_id: str, path: str) -> bytes:
        """One file of an entry, verified."""
        return self.file_bytes(self.entry(entry_id).file(path))

    # --- materialize / export ------------------------------------------------------------------

    def materialize(self, entry_id: str, dest: str | Path, *, slots: Iterable[int] | None = None,
                    account_files: bool = True, cache: bool = True,
                    keep_mtimes: bool = True) -> MaterializeResult:
        """Write an entry (or some of its slots) into ``dest``, an empty or absent folder outside
        the store and the live save folders; every file is verified after writing."""
        dest = Path(dest)
        check_destination(dest, refuse_inside=(self.root,), live=self.live_folders())
        return self._materialize(entry_id, dest, slots=slots, account_files=account_files,
                                 cache=cache, keep_mtimes=keep_mtimes)

    @contextmanager
    def materialized(self, entry_id: str, *, slots: Iterable[int] | None = None,
                     account_files: bool = True, cache: bool = True) -> Iterator[Path]:
        """A verified temporary folder holding the entry, on the store's volume; removed on
        exit, also after an error. For reading only. A lock on ``<folder>.lock`` is held for
        as long as the folder is in use, so no other process's sweep removes it."""
        dest = self._io / TMP / f"mat-{entry_id}-{secrets.token_hex(4)}"
        lock_file = _mat_lock(dest)
        try:
            with safety.exclusive_lock(lock_file, timeout=0):
                try:
                    self._materialize(entry_id, dest, slots=slots, account_files=account_files,
                                      cache=cache, keep_mtimes=True)
                    yield dest
                finally:
                    if dest.exists():
                        try:
                            shutil.rmtree(dest)
                        except OSError as exc:
                            log.warning("could not remove the temporary folder %s: %s",
                                        dest.name, exc)
        finally:
            _unlink_quietly(lock_file)

    def export_entry(self, entry_id: str, dest: str | Path, *, slots: Iterable[int] | None = None,
                     account_files: bool = True, cache: bool = True,
                     keep_mtimes: bool = True) -> MaterializeResult:
        """Materialize to a folder outside the vault (and the live save folders), for other
        tools or another machine."""
        dest = Path(dest)
        check_destination(dest, refuse_inside=(self.vault_root,), live=self.live_folders())
        return self._materialize(entry_id, dest, slots=slots, account_files=account_files,
                                 cache=cache, keep_mtimes=keep_mtimes)

    def _materialize(self, entry_id: str, dest: Path, *, slots: Iterable[int] | None,
                     account_files: bool, cache: bool, keep_mtimes: bool) -> MaterializeResult:
        dest = safety.long_path(dest)
        entry = self.entry(entry_id)
        if slots is not None:
            slots = tuple(slots)
        files = files_to_write(self, entry, slots=slots, account_files=account_files, cache=cache)
        return write_entry(self, entry, files, dest, keep_mtimes=keep_mtimes)

    def live_folders(self) -> discover.LiveFolders:
        """The live save folders (with their xgs twins) nothing may be written into: the ones
        given at open, else the configured live sources (``app_state``) plus the ones
        discovered on this machine."""
        roots = (self._live_roots if self._live_roots is not None
                 else discover.all_live_paths(self._app_state))
        return discover.live_folders(roots)

    @property
    def corrupt_manifests(self) -> dict[str, str]:
        self._refresh()
        return dict(self._corrupt)

    def unreadable_manifests(self) -> dict[str, str]:
        """The manifest files ``entries/`` lists that cannot be read just now (an I/O error,
        not damage: a cloud file not on this machine, a file another program holds open), by
        name and why. What they hold is not known, so nothing they may name may be deleted.
        Looked at again on every call."""
        try:
            listed = _listed_manifests(self._io / ENTRIES)
        except OSError as exc:
            raise StoreUnavailable(f"The vault is not reachable ({exc.strerror or exc}).") from exc
        self._refresh(force=True)
        with self._index_guard:
            missed = [n for n in listed if n not in self._stamps]
            why = dict(self._unreadable)
        return {n: why.get(n, "it could not be read") for n in missed
                if (self._io / ENTRIES / n).exists()}         # not one deleted meanwhile

    def _refresh(self, *, force: bool = False) -> None:
        """Index the manifests of ``entries/`` when it changed since the last look (its
        modification time, D3 2.7) or ``force``: a new one is parsed, or taken from another
        store of this process that parsed it; one that is gone, or no longer the file that was
        read (its size or time), is forgotten. Manifests never change once written."""
        try:
            st = os.stat(self._io / ENTRIES)
        except OSError as exc:
            raise StoreUnavailable(f"The vault is not reachable ({exc.strerror or exc}).") from exc
        if not force and st.st_mtime_ns == self._entries_seen:
            return
        try:
            listed = _listed_manifests(self._io / ENTRIES)
        except OSError as exc:
            raise StoreUnavailable(f"The vault is not reachable ({exc.strerror or exc}).") from exc
        shared = _shared_parses(self._parsed_key, listed)
        with self._index_guard:
            # A folder time this fresh may not have moved for a manifest added within the same
            # clock tick (FAT keeps 2 s): look again next time.
            fresh = time.time() - st.st_mtime < FRESH_SECONDS
            self._entries_seen = None if fresh else st.st_mtime_ns
            for name in [f"{entry_id}.json" for entry_id in self._index] + list(self._corrupt):
                # one this store wrote carries the stamp it had then (review R34-4)
                if name not in listed or self._stamps.get(name) != listed[name]:
                    self._forget(name)
            for name, stamp in listed.items():
                if name in self._stamps:
                    continue
                known = shared.get(name)
                if known is None or known[0] != stamp:
                    parsed = self._parse(name)
                    if parsed is None:
                        continue
                    known = (stamp, parsed)
                    with _PARSED_GUARD:
                        shared[name] = known
                self._stamps[name] = stamp
                self._unreadable.pop(name, None)
                if isinstance(known[1], str):
                    self._corrupt[name] = known[1]
                else:
                    self._index_entry(known[1])

    def _parse(self, name: str) -> StoreEntry | str | None:
        """The manifest file ``name``, parsed and checked; why it is damaged; None when it
        cannot be read now (call under ``_index_guard``: the error is kept for
        :meth:`unreadable_manifests`)."""
        try:
            raw = (self._io / ENTRIES / name).read_bytes()
        except OSError as exc:
            log.warning("could not read the store manifest %s: %s", name, exc)
            self._unreadable[name] = exc.strerror or type(exc).__name__
            return None
        try:
            entry = StoreEntry.from_bytes(raw)
            if entry.id != name[:-5]:
                raise EntryCorrupt(f"names entry {entry.id}")
        except EntryCorrupt as exc:
            log.warning("the store manifest %s is damaged: %s", name, exc)
            return str(exc)
        return entry

    def _forget(self, name: str) -> None:
        """Take a manifest file out of the index (call under ``_index_guard``)."""
        self._stamps.pop(name, None)
        self._corrupt.pop(name, None)
        entry = self._index.pop(name[:-5], None)
        if entry is None:
            return
        for m in entry.members:
            refs = [r for r in self._vids.get(m.vid, ()) if r[0] != entry.id]
            if refs:
                self._vids[m.vid] = refs
            else:
                self._vids.pop(m.vid, None)

    def _index_entry(self, entry: StoreEntry) -> None:
        """Add an entry to the in-memory index (call under ``_index_guard``)."""
        if entry.id in self._index:
            return
        self._index[entry.id] = entry
        for m in entry.members:
            self._vids.setdefault(m.vid, []).append((entry.id, m.slot, m.member))

    def vid_refs(self, vid: str) -> tuple[tuple[str, int, str], ...]:
        """Every (entry id, slot, member) holding ``vid``, newest entry first. In memory."""
        self._refresh()
        with self._index_guard:
            refs = list(self._vids.get(vid, ()))
            return tuple(sorted(refs, key=lambda r: (self._index[r[0]].created_utc, r[0], r[1],
                                                     r[2]), reverse=True))

    def record_damage(self, entry_id: str, fe: FileEntry | None, problem: str,
                      detail: str) -> None:
        """Note in ``state/damage.json`` that a file of an entry (or, with ``fe`` None, its
        manifest) could not be read back intact. Best effort: a read-only store or a busy lock
        only logs it."""
        record = DamageRecord(entry_id, fe.path if fe else "", fe.sha256 if fe else "",
                              problem, detail, iso_utc(self.clock()), iso_utc(self.clock()))
        log.warning("damaged store entry %s %s: %s (%s)", entry_id, record.path, problem, detail)
        if self.read_only:
            return
        try:
            with self._lock():
                write_damage(self.root, merge_damage(read_damage(self.root), record))
        except (safety.LockTimeout, OSError, RuntimeError) as exc:
            log.warning("could not record the damage in the store's damage list: %s", exc)

    def damage(self) -> list[DamageRecord]:
        return read_damage(self.root)

    def manifest_size(self, entry_id: str) -> int:
        """The bytes the entry's manifest takes, as the listing recorded it."""
        self._refresh()
        with self._index_guard:
            stamp = self._stamps.get(f"{entry_id}.json")
            entry = self._index.get(entry_id)
        if stamp is not None:
            return stamp[0]
        if entry is None:
            raise EntryNotFound(entry_id)
        return len(entry.to_bytes())

    def _drop_manifest(self, entry_id: str, *,
                       remove: Callable[[Path], object] = lambda p: p.unlink(missing_ok=True)
                       ) -> None:
        """Delete an entry's manifest (thinning only, under the vault lock, with ``remove``)
        and forget it."""
        name = f"{entry_id}.json"
        remove(self._manifest_path(entry_id))
        safety.fsync_dir(self._io / ENTRIES)
        with self._index_guard:
            self._forget(name)
        with _PARSED_GUARD:
            _PARSED.get(self._parsed_key, {}).pop(name, None)

    def stored_bytes(self) -> int:
        """What the entries take in the store: each object they name once, and the manifests,
        by the sizes the manifests and the listing record (no object file is looked at)."""
        self._refresh()
        with self._index_guard:
            entries = list(self._index.values())
            stamps = dict(self._stamps)
        objects = {fe.sha256: fe.size for e in entries for fe in e.files if fe.inline is None}
        manifests = sum(stamps[f"{e.id}.json"][0] if f"{e.id}.json" in stamps
                        else len(e.to_bytes()) for e in entries)
        return sum(objects.values()) + manifests

    def fsck(self, *, deep: bool = False, repair: bool = False,
             fallbacks: Sequence[Path] = ()) -> "FsckReport":
        """Check the store (D3 2.11): quick, ``deep`` (re-hash everything), ``repair``
        (re-store damaged files from good copies elsewhere). Nothing is ever deleted."""
        from .fsck import fsck

        return fsck(self, deep=deep, repair=repair, fallbacks=fallbacks)

    # --- writing ------------------------------------------------------------------------------

    def add_from_folder(self, folder: str | Path, *, kind: EntryKind, label: str,
                        source: Mapping[str, Any], scope: CaptureScope = CaptureScope(),
                        entry_id: str | None = None, origin: Mapping[str, Any] | None = None,
                        created_local: str | None = None, op_id: str | None = None,
                        reason: str = "", cancel: Callable[[], bool] | None = None,
                        progress: Callable[[int, int], None] | None = None,
                        verify: Callable[[Mapping[str, FileEntry]], None] | None = None,
                        app_version: str | None = None) -> StoreEntry:
        """Keep a folder (a legacy entry's, an import, a materialized entry) as a store entry.
        ``app_version``: the stamp of the app that made the folder's content, when that is not
        the app keeping it now (fold and copy-in keep NMS Save Vault's own old backups).
        ``entry_id`` keeps a given id (fold, copy-in): an entry with that id and the same files
        is returned as is; different files get ``<id>-L``. ``verify`` sees the files read,
        before anything is committed, and may refuse (raise): then no entry is made."""
        folder = Path(folder)
        return self._add(folder, platform=savedir.platform_of(folder), account_key=None,
                         live=False, kind=kind, label=label, source=source, scope=scope,
                         entry_id=entry_id, origin=origin, created_local=created_local,
                         op_id=op_id, reason=reason, cancel=cancel, progress=progress,
                         verify=verify,
                         app_version=None if app_version is None else appinfo.checked(app_version))

    def add_from_live(self, target_dir: str | Path, *, platform: Platform, account_key: str,
                      kind: EntryKind, label: str, scope: CaptureScope,
                      op_id: str | None = None, reason: str = "",
                      finish: Callable[[list[MemberRecord]], str | None] | None = None,
                      app_version: str | None = None) -> StoreEntry:
        """Keep (part of) a live save folder; it is only read. ``finish`` sees the member
        records before the commit: it may refuse (raise) or return the label to use.
        ``app_version``: the stamp of the operation this copy is part of, so the entry names
        the same app as the operation's journal lines."""
        target_dir = Path(target_dir)
        if target_dir.is_dir() and savedir.platform_of(target_dir) != platform:
            raise StoreError(f"That folder is not a {platform} save folder.")
        source = {"type": "live", "platform": platform, "account_key": account_key,
                  "folder": folder_identity(target_dir)}
        return self._add(target_dir, platform=platform, account_key=account_key, live=True,
                         kind=kind, label=label, source=source, scope=scope, entry_id=None,
                         origin=None, created_local=None, op_id=op_id, reason=reason,
                         cancel=None, progress=None, finish=finish,
                         app_version=None if app_version is None else appinfo.checked(app_version))

    def _add(self, folder: Path, **kw) -> StoreEntry:
        """Capture and commit; once more when a thinning (another window or app) removed an
        object this capture had found already kept, between finding it and the commit (it
        failed as "damaged, Run Check vault"; nothing had been committed). A thinning of many
        entries can remove another between tries (REVIEW_CORE CORE-05): a few tries."""
        for _attempt in range(THINNED_TRIES - 1):
            try:
                return self._add_once(folder, **kw)
            except _Thinned:
                log.info("a thinning removed a kept copy this capture shared; taking it again")
        return self._add_once(folder, **kw)

    def _add_once(self, folder: Path, *, platform: Platform, account_key: str | None, live: bool,
                  kind: EntryKind, label: str, source: Mapping[str, Any], scope: CaptureScope,
                  entry_id: str | None, origin: Mapping[str, Any] | None,
                  created_local: str | None, op_id: str | None, reason: str,
                  cancel: Callable[[], bool] | None,
                  progress: Callable[[int, int], None] | None,
                  finish: Callable[[list[MemberRecord]], str | None] | None = None,
                  verify: Callable[[Mapping[str, FileEntry]], None] | None = None,
                  app_version: str | None = None) -> StoreEntry:
        if kind not in ENTRY_KINDS:
            raise ValueError(f"not an entry kind: {kind!r}")
        if entry_id is not None and not is_entry_id(entry_id):
            raise ValueError(f"not an entry id: {entry_id!r}")
        if created_local is not None:
            _parse_local(created_local)
        self._require_writable()
        folder = capture.long_path(folder)
        if not folder.is_dir():
            raise StoreError("The folder to keep is not reachable.")
        plan = capture.plan(folder, platform, kind=kind, scope=scope, live=live)
        self._require_space(plan.object_bytes(self.inline_max))
        records: dict[str, FileEntry] = {}
        stats = {}
        total = len(plan.files) + len(plan.made)
        done = 0
        sources = [(rel, path, None) for rel, path in plan.files]
        made = [(rel, None, item) for rel, item in plan.made.items()]
        for rel, path, item in sources + made:
            if path is not None:
                data, st = capture.read_stable(path, rel)
                mtime_ns = st.st_mtime_ns
            else:
                data, mtime_ns = item
            records[rel] = self.store_file(rel, data, mtime_ns)
            if path is not None and capture.wants_stats(platform, rel):
                stats[rel] = capture.stats_of(data)
            del data
            done += 1
            if progress is not None:
                progress(done, total)
            if cancel is not None and cancel():
                raise Cancelled("Cancelled. Nothing was kept.")
        members, notes, absent = capture.describe_members(folder, platform, records, stats,
                                                          plan.slots)
        plan.require_consistent(records)
        if finish is not None:
            label = finish(members) or label
        if verify is not None:
            verify(records)
        for note in notes:
            log.warning("keeping a copy of %s: %s", folder.name, note)
        fields = dict(kind=kind, label=label, reason=reason, op_id=op_id,
                      app_version=app_version or self.app_version, platform=platform,
                      account_key=account_key,
                      source=dict(source), scope=plan.scope,
                      origin=None if origin is None else dict(origin),
                      files=list(records.values()), members=members,
                      account=capture.account_paths(plan, records), xbox=plan.xbox, notes=notes,
                      absent=absent)
        return self._commit(fields, entry_id=entry_id, created_local=created_local)

    def merged_copy(self, source: StoreEntry, source_store_id: str) -> StoreEntry | None:
        """The entry here that already is ``source`` (D3 4.8): merged from that store, or
        through another one (the chain in ``origin``), or from this very store, or with the same
        id and contents. None when this vault does not have it."""
        self._refresh()
        return self._merged_copy(source, source_store_id)

    def _merged_copy(self, source: StoreEntry, source_store_id: str) -> StoreEntry | None:
        wanted = {(source_store_id, source.id)} | _lineage(source.origin)
        mine = self._index.get(source.id)
        if mine is not None and mine.body_sha256 == source.body_sha256:
            return mine
        for existing in self._index.values():
            if wanted & (_lineage(existing.origin) | {(self.store_id, existing.id)}):
                return existing
        return None

    def add_merged(self, source: StoreEntry, *, source_store_id: str
                   ) -> tuple[StoreEntry, Literal["new", "renamed", "same"]]:
        """Commit another store's entry (D3 4.8). Its objects must already be here (the caller
        copied them, verified). Under the lock: an entry already merged from that store, or the
        same id with the same ``body_sha256``, is returned as it is ("same"); an id this vault
        already uses for other contents is imported as ``<id>-m<n>`` ("renamed"). ``origin``
        names the other store and entry."""
        self._require_writable()
        origin: dict[str, Any] = {"store_id": source_store_id, "entry_id": source.id}
        if source.origin:
            origin["source_origin"] = dict(source.origin)
        try:
            with self._lock():
                self._require_store_mode()
                self._refresh(force=True)
                have = self._merged_copy(source, source_store_id)
                if have is not None:
                    return have, "same"
                catalog_ids = self._catalog_ids()
                new_id, status = source.id, "new"
                if (new_id in self._index or self._manifest_path(new_id).exists()
                        or new_id in catalog_ids):
                    n = 1
                    while True:
                        tail = f"-m{n}"
                        new_id = source.id[:MAX_ENTRY_ID - len(tail)] + tail
                        if not (new_id in self._index or self._manifest_path(new_id).exists()
                                or new_id in catalog_ids):
                            break
                        n += 1
                    status = "renamed"
                fields = {f.name: getattr(source, f.name) for f in dataclasses.fields(source)
                          if f.name != "body_sha256"}
                # What names the other machine's live folder or operation means nothing here: the
                # Undo of a live folder must never pick a merged snapshot (liveops/panic.py).
                fields["source"] = {k: v for k, v in source.source.items() if k != "folder"}
                fields["op_id"] = None
                entry = StoreEntry.new(**dict(fields, id=new_id, origin=origin))
                self._check_present(entry)
                self._write_manifest(entry)
        except safety.LockTimeout as exc:
            raise StoreBusy() from exc
        self._check_present(entry)
        return entry, status  # type: ignore[return-value]

    def _require_space(self, needed: int) -> None:
        try:
            free = shutil.disk_usage(self.root).free
        except OSError as exc:
            raise StoreUnavailable(f"The vault is not reachable ({exc.strerror or exc}).") from exc
        if free < needed + SPACE_MARGIN:
            raise InsufficientSpace(needed + SPACE_MARGIN)

    def _commit(self, fields: dict[str, Any], *, entry_id: str | None,
                created_local: str | None) -> StoreEntry:
        """The commit point: under the vault lock, re-check the mode, settle the id (unique
        across the catalog and the store) and write the manifest."""
        now = _aware(self.clock())
        local = now.astimezone().replace(tzinfo=None)
        # A kept time (fold, copy-in: the legacy entry's) is when the entry was made, in UTC too.
        made = _aware(_parse_local(created_local)) if created_local else now
        fields = dict(fields, created_utc=iso_utc(made),
                      created_local=created_local or local.isoformat(timespec="seconds"))
        try:
            with self._lock():
                self._require_store_mode()
                self._refresh(force=True)           # ids are settled against every manifest
                if entry_id is not None:
                    existing = self._index.get(entry_id)
                    if existing is not None and _same_files(existing.files, fields["files"]):
                        return existing
                    if existing is not None or self._manifest_path(entry_id).exists():
                        entry_id = self._free_id(entry_id, suffix="-L", first_suffix="",
                                                 catalog_ids=self._catalog_ids())
                else:
                    stamp = f"{fields['kind']}-{_id_tag(fields)}-{local:%Y%m%d-%H%M%S}"
                    entry_id = self._free_id(stamp, catalog_ids=self._catalog_ids())
                entry = StoreEntry.new(id=entry_id, **fields)
                try:
                    self._check_present(entry)
                except ObjectMissing as exc:        # thinned since it was found: none kept
                    raise _Thinned(exc.digest, exc.detail) from None
                self._write_manifest(entry)
        except safety.LockTimeout as exc:
            raise StoreBusy() from exc
        self._check_present(entry)
        return entry

    def _free_id(self, stem: str, *, suffix: str = "", catalog_ids: frozenset[str] = frozenset(),
                 first_suffix: str = "-") -> str:
        """``stem + suffix``, else with ``-2``, ``-3``... after it (``2``... with
        ``first_suffix=""``): the first not taken in the catalog or the store. The stem is
        shortened as needed so no id is longer than an id may be."""
        def taken(candidate: str) -> bool:
            return (candidate in catalog_ids or candidate in self._index
                    or self._manifest_path(candidate).exists())

        def fit(end: str) -> str:
            return stem[:MAX_ENTRY_ID - len(end)] + end

        if not taken(fit(suffix)):
            return fit(suffix)
        n = 2
        while taken(fit(f"{suffix}{first_suffix}{n}")):
            n += 1
        return fit(f"{suffix}{first_suffix}{n}")

    def _catalog_ids(self) -> frozenset[str]:
        try:
            return frozenset(e.id for e in catalog.Vault(self.vault_root).load().entries)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StoreError(f"The vault catalog cannot be read ({exc}).") from exc

    def _manifest_path(self, entry_id: str) -> Path:
        return self._io / ENTRIES / f"{entry_id}.json"

    def _write_manifest(self, entry: StoreEntry) -> None:
        raw = entry.to_bytes()
        dest = self._manifest_path(entry.id)
        # Not named after the id: a long id would push the temp path past Windows' limit.
        tmp = self._io / TMP / f"entry.{os.getpid()}.{secrets.token_hex(4)}.part"
        try:
            with open(tmp, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            self._fault("entry.before_replace")
            safety.durable_replace(tmp, dest)           # COMMIT POINT
            safety.fsync_dir(dest.parent)
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
        try:                            # as written: one replaced on disk since is read again
            st = os.stat(dest)
            stamp: _Stamp | None = (st.st_size, st.st_mtime_ns)
        except OSError:
            stamp = None                # then the next look reads it again (review R34-4)
        with self._index_guard:
            self._forget(dest.name)
            self._index_entry(entry)
            if stamp is not None:
                self._stamps[dest.name] = stamp
        self._fault("entry.after_replace")

    def _check_present(self, entry: StoreEntry) -> None:
        """Every object the new entry references is on disk with its size. Checked under the
        vault lock before the manifest is written (the objects were put before the lock, and
        thinning deletes, under the lock, an object no manifest names: then nothing is
        committed), and again after it (a medium that lost a rename shows here, not at the
        next read)."""
        for fe in entry.files:
            if fe.inline is None and self.objects.size_of(fe.sha256) != fe.size:
                raise ObjectMissing(fe.sha256, f"{fe.path} of the new entry {entry.id}")

    @classmethod
    def open(cls, vault_root: str | Path, *, lock: Callable[[], AbstractContextManager],
             app_version: str | None = None, clock: Callable[[], datetime] = utc_now,
             live_roots: Sequence[Path] | None = None,
             faults: FaultHook | None = None,
             app_state: AppState | None = None, read_only: bool = False,
             for_rollback: bool = False) -> "VersionStore":
        """Open the store of a vault in store mode. Raises StoreUnavailable (vault gone, FORMAT
        unreadable), StoreNotUpgraded (legacy or upgrading vault), StoreTooNew (needs a newer
        app to read). Opens read-only when only writing needs a newer app, the medium cannot be
        written, or the file system cannot lock. ``live_roots``: the live save folders nothing
        is ever written into; None means the live sources of ``app_state`` plus the ones
        discovered on this machine. ``read_only``: only look - nothing in the vault is written,
        not even a probe or the sweep of old temp files. ``for_rollback``: an undo of the upgrade
        that was interrupted reads the store although the vault is marked as being upgraded
        (read-only)."""
        vault_root = Path(vault_root)
        if not vault_root.is_dir():
            raise StoreUnavailable("The vault is not reachable.")
        if for_rollback:
            read_only = True
        else:
            _require_store_mode(vault_root)
        store = cls(vault_root, read_format(store_root(vault_root)), lock=lock,
                    app_version=app_version, clock=clock, live_roots=live_roots, faults=faults,
                    app_state=app_state)
        if read_only:
            store.read_only_reason = "asked"
        elif store.format.write_compat > STORE_VERSION:
            store._set_read_only("too-new", "This vault was upgraded by a newer NMS Save Vault; "
                                 "it opens read-only. Update the app to write to it.")
        else:
            store._probe_writable()
        return store

    # --- internals shared by the later steps ------------------------------------------------

    def _set_read_only(self, reason: ReadOnlyReason, text: str) -> None:
        if self.read_only_reason is None:
            self.read_only_reason = reason
        self.warnings.append(text)
        log.warning(text)

    def _probe_writable(self) -> None:
        tmp = self._io / TMP
        probe = tmp / f"probe.{os.getpid()}.{secrets.token_hex(4)}.part"
        try:
            tmp.mkdir(exist_ok=True)
            probe.write_bytes(b"")
            probe.unlink()
        except OSError as exc:
            self._set_read_only("medium", f"The vault cannot be written here ({exc.strerror or exc}); "
                                "it opens read-only.")
            return
        warning = None
        try:
            with self._lock() as handle:
                warning = getattr(handle, "warning", None)
        except safety.LockTimeout:
            pass        # busy is not unsupported: a timeout never makes the store read-only
        if warning:
            self._set_read_only("no-lock", "The vault's drive does not support file locking; "
                                "it opens read-only.")
            return      # without locks the sweep could not tell a folder in use from a leftover
        self._sweep_tmp()

    def _sweep_tmp(self) -> None:
        """Remove this app's leftovers in ``store/tmp`` older than an hour: ``*.part`` files and
        ``mat-*`` folders. Younger ones may be another process's work in progress; a ``mat-*``
        folder is removed only when its lock is free (no live :meth:`materialized` holds it)."""
        cutoff = time.time() - TMP_MAX_AGE
        try:
            items = list((self._io / TMP).iterdir())
        except OSError as exc:
            log.warning("could not list the store's temp folder: %s", exc)
            return
        for p in items:
            try:
                if p.lstat().st_mtime >= cutoff:
                    continue
                if p.is_file() and p.name.endswith(".part"):
                    p.unlink()
                elif p.is_dir() and not p.is_symlink() and p.name.startswith("mat-"):
                    if not _remove_if_unlocked(p, _mat_lock(p), shutil.rmtree):
                        continue
                elif p.is_file() and p.name.startswith("mat-") and p.name.endswith(".lock") \
                        and not p.with_suffix("").exists():
                    if not _remove_if_unlocked(None, p, None):
                        continue
                else:
                    continue
                log.info("removed the stale store temp item %s", p.name)
            except OSError as exc:
                log.warning("could not remove the stale store temp item %s: %s", p.name, exc)

    def _require_store_mode(self) -> None:
        _require_store_mode(self.vault_root)

    def _require_writable(self) -> None:
        self._require_store_mode()
        if self.read_only_reason == "too-new":
            raise StoreTooNew()
        if self.read_only_reason is not None:
            raise StoreUnavailable(self.warnings[0] if self.warnings
                                   else "The vault is open read-only.")

    def _fault(self, point: str) -> None:
        if self._faults is not None:
            self._faults(point)


def _listed_manifests(folder: Path) -> dict[str, _Stamp]:
    """Each manifest file of ``entries/`` with its size and time, from the listing (on Windows
    the listing carries them: no stat per file)."""
    out: dict[str, _Stamp] = {}
    with os.scandir(folder) as it:
        for item in it:
            if item.name.endswith(".json"):
                try:
                    st = item.stat()
                except OSError:
                    continue                            # gone since the listing
                out[item.name] = (st.st_size, st.st_mtime_ns)
    return out


def _shared_parses(key: tuple[str, str], listed: Mapping[str, _Stamp]) -> _Parsed:
    """The manifests of this vault parsed in this process, less the ones no longer listed."""
    with _PARSED_GUARD:
        parsed = _PARSED.pop(key, None) or {}
        for name in [n for n in parsed if n not in listed]:
            del parsed[name]
        _PARSED[key] = parsed                           # the one used last goes last
        while len(_PARSED) > _PARSED_VAULTS:
            _PARSED.popitem(last=False)
        return parsed


def _mat_lock(folder: Path) -> Path:
    return folder.with_name(folder.name + ".lock")


def _remove_if_unlocked(item: Path | None, lock_file: Path,
                        remove: Callable[[Path], None] | None) -> bool:
    """Remove ``item`` (with ``remove``) and then ``lock_file``, only when the lock is free
    now. False when someone holds it: the item is in use."""
    try:
        with safety.exclusive_lock(lock_file, timeout=0):
            if item is not None and remove is not None:
                remove(item)
    except (safety.LockTimeout, RuntimeError):     # another process; or this very thread
        return False
    _unlink_quietly(lock_file)
    return True


def _unlink_quietly(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:      # Windows: another process opened it meanwhile; harmless
        log.info("could not remove the lock file %s: %s", path.name, exc)


def _lineage(origin: Mapping[str, Any] | None) -> set[tuple[str, str]]:
    """Every (store id, entry id) an entry came through, following ``source_origin``."""
    out: set[tuple[str, str]] = set()
    while isinstance(origin, Mapping):
        store_id, entry_id = origin.get("store_id"), origin.get("entry_id")
        if isinstance(store_id, str) and isinstance(entry_id, str):
            out.add((store_id, entry_id))
        origin = origin.get("source_origin")
    return out


def _id_tag(fields: Mapping[str, Any]) -> str:
    """The middle of a new entry's id: its platform, or ``gog`` for what was taken from GOG's
    folder, so a GOG backup is never named a Steam one (GGF 2026-11-26). The manifest keeps
    the platform, ``steam``: nothing reads it back from the id."""
    source = fields.get("source") or {}
    if source.get("store") in ("steam", "gog", "xbox"):    # said by the maker (an edit's extract)
        return source["store"]
    name = fields.get("account_key") or source.get("account_key") or source.get("name")
    return store_of(fields["platform"], name)


def _same_files(a: Sequence[FileEntry], b: Sequence[FileEntry]) -> bool:
    key = lambda f: (f.path, f.size, f.sha256)   # noqa: E731
    return sorted(map(key, a)) == sorted(map(key, b))


def _require_store_mode(vault_root: Path) -> None:
    mode = vault_mode(vault_root)
    if mode == "upgrading":
        raise StoreNotUpgraded("The vault is being upgraded.")
    if mode == "legacy" and store_root(vault_root).exists():
        raise StoreUnavailable(DAMAGED_STORE_TEXT)       # a store/ folder whose FORMAT is gone
    if mode != "store":
        raise StoreNotUpgraded("Upgrade the vault first (Tools > Vault upgrade, or nmsvault-cli store upgrade).")


def vault_lock(vault_root: str | Path) -> Callable[[], AbstractContextManager]:
    """D1's vault lock, the one every vault commit takes (D3 2.12)."""
    from ..organizer import store as organizer_store

    path = organizer_store.store_root(Path(vault_root)) / organizer_store.LOCK
    return lambda: safety.exclusive_lock(path)


def open_store(vault_root: str | Path, *, live_roots: Sequence[Path] | None = None,
               app_state: AppState | None = None,
               clock: Callable[[], datetime] = utc_now) -> VersionStore:
    """Open a vault's store with the app's defaults: D1's vault lock and this app's version.
    ``app_state``: the app's configuration (its live sources are never written into)."""
    return VersionStore.open(vault_root, lock=vault_lock(vault_root), clock=clock, live_roots=live_roots, app_state=app_state)
