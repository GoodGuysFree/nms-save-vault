"""The core's public API: everything another app (NMS Savecraft) may use of the core.

An app that bundles the core imports this module only, never the modules behind it; those
can change in any release. What is here is versioned:

- ``CORE_VERSION`` is the release the core came from (the Vault release tag, without ``v``).
- ``API_VERSION`` goes up when a name here is removed or changes meaning, including a
  function's parameters or a type's fields. Adding keeps it. ``tests/test_core_api.py`` pins
  all of that, so neither happens by accident.

It reads where the saves and the vault are, the saves on disk and what is in them (every
inventory slot by slot: :func:`inventories_of`; every asset with the key that tells it apart
across versions and saves: :func:`assets_of`), the
vault's stored versions, and which versions an app made (the last version before it changed
a slot). It writes live saves one way only: an edit of a live save (Steam, GOG, or Xbox and
Game Pass), and its undo, through
a :class:`LiveSession` - the same preserve, journal, check, rollback and undo as every write NMS
Save Vault makes, under the same lock, so the two apps never write at once. In the vault it
also pins entries and versions, and thins the vault when the user asks (:func:`plan_thin`
shows what would go, :func:`run_thin` deletes the rows the user left ticked:
docs/thinning.md).

Saves are read by readable field names (``get(root, "PlayerStateData", "Units")``); the
obfuscated keys stay inside the core. :func:`get` refuses a path through an ownership field
(platform ids and user names: ``Owner``, ``UID``, ...) with :class:`PrivacyError`. A subtree it
returns, and ``DecodedSave.root``, can still hold them: an app must never show or keep a raw
subtree.
"""
from __future__ import annotations

import logging
import os
import threading
import typing
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from . import accountdata, discover, gameversion, locations, safety, savedir, state
from .livezip import LiveZip, LiveZipError
from .vaultmove import VaultMove, VaultMoveError
from . import storage as _storage
from .storage import (StorageBusy, StorageCopy, StorageError, StorageFile, StorageRestore,
                      StorageSummary)
from . import platform as hostmod
from .appinfo import CORE_VERSION, VAULT, AppIdentity, app_of, current, is_stamp, set_app
from .index.extract import CtxInput, SaveInput, contexts_of
from .index.assets import INDEX_VERSION
from .index.assets import KINDS as ASSET_KINDS
from .index.assets import VOLATILE as ASSET_VOLATILE
from .index.assets import Asset, assets_of, state_of
from .index.inventory import Inventory, Slot, SpecialSlot, inventories_of
from .index import privacy
from .index.nodes import PrivacyError, get, items
from .liveops import (context_for, execute, pending_recovery, plan_undo, resolve_recovery,
                      take_settled)
from .liveops.classic import _ad_hoc
from .liveops.context import OpContext
from .liveops import account as _account
from .liveops.account import (UNLOCK_LISTS, AccountChange, AccountPlan, plan_unlock,
                              plan_unlock_undo, write_unlock)
from .liveops.duplicate import plan_duplicate
from .liveops.edit import plan_edit, plan_edits
from .liveops.errors import ConfirmationRequired, LiveOpError, TargetError
from .liveops.targets import canonical, resolve_target
from .liveops.model import OpOutcome, PlacePlan, Severity
from .catalog import Vault
from .liveops import opjournal as _journal
from .liveops.opjournal import OPS, machine_id, read_ops, read_ops_at
from .organizer import Organizer, provenance
from .organizer import store as orgstore
from .store import versionstore
from .store.damage import DAMAGE_JSON
from .organizer.journal import Journal
from .organizer.model import LiveTarget, ModelError, pid_from_id
from .organizer.provenance import AppChange, Before, KeptCopy
from .organizer.scanner import live_refs
from .organizer.store import OrganizerStore
from . import saveedit, savejson, savepatch
from .saveedit import EditRefused
from .savedir import MemberView, SaveDirView, SlotView
from .savejson import DecodedSave, SaveDecodeError, decode_save
from .savepatch import (AddMember, Insert, PatchRefused, Remove, Replace, Steps, dumps,
                        dumps_named)
from .store import (
    FileEntry,
    StoreEntry,
    StoreError,
    StoreNotUpgraded,
    StoreTooNew,
    StoreUnavailable,
    ThinError,
    VersionStore,
    vault_lock,
)
from .store import thinning as _thinning
from .store.thinning import (
    ThinCandidate,
    ThinKept,
    ThinnedEntry,
    ThinPlan,
    ThinProgress,
    ThinResult,
    ThinSave,
    pin_entry,
    pin_version,
    pinned_entries,
    pinned_versions,
    plan_thin,
    thinned_entries,
    thinning_pending,
    unpin_entry,
    unpin_version,
    vault_size,
)

API_VERSION = 1

PLATFORMS = ("steam", "xbox")

__all__ = [
    "API_VERSION", "CORE_VERSION", "PLATFORMS",
    # who is writing (every vault record names its app)
    "VAULT", "AppIdentity", "app_of", "current", "is_stamp", "set_app",
    # where things are, whether the game runs, and whether another app changed the vault
    "create_vault", "default_vault_dir", "game_running", "live_save_dirs", "vault_app_found",
    "vault_dir", "writes_open",
    # the user's own copies: a full backup of the live folders into the vault, a zip outside it
    "LiveBackup", "LiveZip", "LiveZipError", "back_up_live", "zip_live_folders",
    # the asset storage in the vault (an app's parked items, one file each) and its dated copies
    "StorageBusy", "StorageCopy", "StorageError", "StorageFile", "StorageRestore",
    "StorageSummary", "copy_storage", "restore_storage", "storage_copies", "storage_dir",
    "storage_lock", "storage_summary",
    # moving the whole vault to another folder
    "VaultMove", "VaultMoveError", "move_vault",
    "vault_stamp",
    # the saves on disk
    "MemberView", "SaveDirView", "SlotView", "platform_of", "scan_save_dir",
    # what is in a save
    "CtxInput", "DecodedSave", "SaveDecodeError", "SaveInput", "contexts_of", "decode_save",
    "PrivacyError", "game_version_status", "get", "items", "known_game_version",
    "playthrough_of", "read_member",
    "owned", "owner_time", "player_name", "read_account", "rehomed",
    "UNLOCK_LISTS", "UnlockPlan",
    "Inventory", "Slot", "SpecialSlot", "inventories_of",
    "ASSET_KINDS", "ASSET_VOLATILE", "Asset", "INDEX_VERSION", "assets_of", "state_of",
    # the vault's stored versions
    "FileEntry", "StoreEntry", "StoreError", "StoreNotUpgraded", "StoreTooNew",
    "StoreUnavailable", "VaultReader", "open_vault",
    # which versions an app made, and the last one before its change
    "AccountChange", "AppChange", "Before", "KeptCopy", "LiveTarget", "VaultHistory",
    "open_history", "slot_of",
    # an edit of a live save, and its undo
    "AddMember", "Insert", "Remove", "Replace", "dumps", "dumps_named",
    # changes an app holds before it writes them: shown first, then written as one
    "Steps", "edit_text", "edit_text_parts", "parse_text", "root_with_parts", "save_text",
    "ConfirmationRequired", "EditRefused", "LiveOpError", "PatchRefused", "TargetError",
    "Interrupted", "LiveSession", "Notice", "SEVERITIES", "WRITE_STATUSES", "WritePlan",
    "WriteResult", "open_live",
    # thinning the vault when the user asks, pins, the vault's size (docs/thinning.md)
    "ThinCandidate", "ThinError", "ThinKept", "ThinPlan", "ThinProgress", "ThinResult",
    "ThinSave", "ThinnedEntry", "finish_thinning", "plan_thin", "run_thin", "thinned_entries",
    "thinning_pending", "pin_entry", "pin_version", "pinned_entries", "pinned_versions",
    "unpin_entry", "unpin_version", "vault_size",
]

log = logging.getLogger(__name__)


def writes_open(vault_root: str | Path | None = None) -> bool:
    """Whether a write through the vault at ``vault_root`` (default :func:`vault_dir`) may have
    been cut off: its journal holds an op without its last event, or this machine holds an
    open-op marker (an op recorded in another vault). Only reads the journal and the markers:
    no lock, no write, no session - cheap enough for an app's start (GGF 2026-11-28). False is
    safe: every live write is journaled, and the record is on the disk before the first byte
    of a save changes, so a cut-off write is always found. True: open a session and ask
    :meth:`LiveSession.interrupted`, then :meth:`LiveSession.settled`. A journal that cannot
    be read answers True."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    journal = root / "organizer" / OPS
    try:
        if journal.exists() and not journal.is_file():
            return True                 # there, but not a journal this core can read
        if journal.exists() and any(r.open for r in read_ops_at(journal).values()):
            return True
    except (OSError, ValueError, KeyError):
        return True
    try:
        return bool(_journal.list_markers(hostmod.Host.current()))
    except OSError:
        return True


def vault_dir() -> Path:
    """The vault to share: the folder chosen in NMS Save Vault when its settings name one -
    even when it cannot be found now (a drive not connected: then nothing is written until it
    is back, never into another vault) - else :func:`default_vault_dir`."""
    return state.chosen_vault() or default_vault_dir()


def vault_app_found() -> bool:
    """Whether NMS Save Vault is set up on this machine: the pointer it writes whenever it
    saves its settings, or a ``state.json`` of its own (one with its ``sources``), where an app
    sharing the vault looks for them. False when neither is there: NMS Save Vault has never run
    here (or its settings were removed), so it cannot be told of a change. Never raises."""
    for path in state.state_candidates():
        try:
            if not path.is_file():
                continue
            if path.name == state.POINTER:
                return True
            if "sources" in state._read_json(path):
                return True
        except OSError:
            continue
    return False


def default_vault_dir() -> Path:
    """Where NMS Save Vault puts a new vault; an app that starts the vault for a user without
    NMS Save Vault puts it here, so a later install finds it."""
    return locations.default_vault_dir()


def create_vault(vault_root: str | Path | None = None, *,
                 chosen_missing_ok: bool = False) -> Path:
    """Start the vault for a user without NMS Save Vault: at ``vault_root`` (default
    :func:`vault_dir`, which is :func:`default_vault_dir` until NMS Save Vault chooses one),
    laid out as NMS Save Vault lays out a vault it creates, so a later install of it takes the
    vault as its own. A vault already there is left as it is. Returns the vault's folder.
    Raises :class:`StoreNotUpgraded` for a vault of NMS Save Vault's older layout (only NMS
    Save Vault upgrades one, when its user asks) and :class:`StoreUnavailable` when the folder
    cannot be made, or when the vault NMS Save Vault chose cannot be found (its drive not
    connected): no other vault is started then, unless the user chose to start this one
    instead (``chosen_missing_ok``)."""
    chosen = state.chosen_vault()
    missing = chosen is not None and not chosen.is_dir()
    # a vault started instead of a missing chosen one goes to the default place, never to
    # the missing one's own path (an unmounted drive's mount point: review R7-4)
    root = Path(vault_root) if vault_root is not None else (
        default_vault_dir() if missing and chosen_missing_ok else vault_dir())
    if missing and not chosen_missing_ok:
        raise StoreUnavailable("The vault chosen in NMS Save Vault cannot be found: connect "
                               "the drive it is on. No other vault is started meanwhile.")
    if versionstore.vault_mode(root) != "legacy":
        return root                       # in store mode already (or being upgraded by Vault)
    existed = root.exists()
    if existed and not root.is_dir():
        raise StoreUnavailable("The vault folder cannot be made here: a file has its name.")
    try:
        empty = not existed or not any(root.iterdir())
    except OSError as exc:
        raise StoreUnavailable(f"The vault folder cannot be read "
                               f"({exc.strerror or type(exc).__name__}).") from exc
    if not empty:
        # NMS Save Vault's rule: only a missing or completely empty folder becomes a new vault
        raise StoreNotUpgraded("That folder is not empty and holds no vault Savecraft can use. "
                               "Open it in NMS Save Vault, or choose an empty folder; nothing "
                               "was changed.")
    store = versionstore.store_root(root)
    made = [p for p in (store, orgstore.store_root(root)) if not p.exists()]
    try:
        root.mkdir(parents=True, exist_ok=True)
        started = versionstore.start_new_vault(root)
    except OSError as exc:
        _undo_new_vault(root, existed, made)        # only what this call made
        raise StoreUnavailable(f"The vault folder cannot be made here "
                               f"({exc.strerror or type(exc).__name__}).") from exc
    if versionstore.vault_mode(root) == "store":
        return root                                 # this call's, or another app's just now
    if not started:
        # another app is starting this vault (it holds the lock or got there first): what it
        # made is never removed
        raise StoreUnavailable("The vault is being started by another app just now; try again "
                               "in a moment.")
    raise StoreUnavailable("The vault could not be started here.")


def _undo_new_vault(root: Path, existed: bool, made: list[Path]) -> None:
    """A vault this call was starting failed part-way: remove the folders it made (the store,
    the lock's folder) and the vault folder when this call made it and it is empty again, so a
    retry finds what it found. Nothing another app made is touched."""
    import shutil
    try:
        for path in made:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
        if not existed and root.is_dir() and not any(root.iterdir()):
            root.rmdir()
    except OSError:
        log.warning("a vault that failed to start could not be cleared away")


def live_save_dirs() -> list[Path]:
    """Every live save folder on this machine: Steam and GOG account folders, then Microsoft
    Store / Game Pass ones."""
    return [*locations.find_live_save_dirs(), *locations.find_microsoft_save_dirs()]


@dataclass(frozen=True)
class LiveBackup:
    """What :func:`back_up_live` did with one live save folder: the id of the full backup it
    made (``entry_id``), else why not: ``skipped`` (it holds no saves) or ``error``. The last
    one is the asset storage when ``storage`` is True: ``folder`` is :func:`storage_dir`,
    ``entry_id`` the id of the copy made (:func:`storage_copies`), ``skipped`` when it did not
    change since the last copy."""
    folder: Path
    entry_id: str | None
    skipped: str
    error: str
    storage: bool = False


def back_up_live(vault_root: str | Path | None, folders: Iterable[str | Path], *,
                 label: str = "", warnings: list[str] | None = None,
                 include_storage: bool = True) -> list[LiveBackup]:
    """A full backup of each live save folder (Steam, GOG, an Xbox account's) into the vault
    at ``vault_root`` (None: :func:`vault_dir`), as NMS Save Vault's File > Back up all live
    folders now makes them: one after another, a folder named twice once, one without saves
    skipped, one that fails reported while the others still go. ``label`` names each backup;
    ``warnings`` collects what the user should see. The live folders are only read; the
    vault's lock keeps this apart from every other write to it, by any app. With
    ``include_storage`` a dated copy of the asset storage is made too (:func:`copy_storage`),
    reported last, when the vault has a storage. Call :func:`set_app` first. Raises
    :class:`StoreUnavailable` (no vault there: its drive not connected),
    :class:`StoreNotUpgraded` or :class:`StoreTooNew` as :func:`open_live` does."""
    if current().name == VAULT:
        raise ValueError("name the app with set_app() before writing")
    root = Path(vault_root) if vault_root is not None else vault_dir()
    if not root.is_dir():
        raise StoreUnavailable("The vault cannot be found: connect the drive it is on. "
                               "Nothing was backed up.")
    VersionStore.open(root, lock=vault_lock(root), live_roots=(), read_only=True)
    from . import operations

    done = operations.back_up_folders(Vault(root), [Path(f) for f in folders],
                                      label_for=lambda _folder: label, warnings=warnings)
    out = [LiveBackup(d.folder, d.entry.id if d.entry is not None else None, d.skipped,
                      d.error) for d in done]
    if include_storage and (root / _storage.STORAGE_DIR).is_dir():
        out.append(_storage_backup(root, label))
    return out


def _storage_backup(root: Path, label: str) -> LiveBackup:
    folder = root / _storage.STORAGE_DIR
    try:
        made = _storage.make_copy(root, label=label, why="backup")
    except (StorageError, StoreError, OSError) as exc:
        log.warning("copying the storage failed: %s", exc)
        return LiveBackup(folder, None, "", str(exc), storage=True)
    return LiveBackup(folder, made.copy.id if made.copy else None, made.skipped, "",
                      storage=True)


def zip_live_folders(folders: Iterable[str | Path], dest_zip: str | Path, *,
                     progress: Callable[[int, int], None] | None = None,
                     replace: bool = False,
                     vault_root: str | Path | None = None,
                     include_storage: bool = True) -> LiveZip:
    """One zip at ``dest_zip`` of every file of each live save folder (Xbox: its
    ``containers.index`` and blobs too), one top-level folder per save folder named by its
    platform and folder (``Steam - st_...``, ``GOG - DefaultUser``, ``Xbox - ...``): the user's
    own copy, outside the vault. Each file is checked in the zip against what was read; the zip
    is written under a temporary name and renamed only when whole, so a failed run leaves no
    half zip. The live folders and the vault are never written. Refused (nothing written), and
    every read or write failure, raise :class:`LiveZipError` (``refused`` says which): a
    destination inside the vault (``vault_root``, None: :func:`vault_dir`) or inside a live
    save folder, an existing file unless ``replace``. ``progress(done, total)`` after each
    file; run it on a worker thread. With ``include_storage`` the asset storage's files go in
    too, under ``Storage/``, when the vault has a storage (read under :func:`storage_lock`:
    raises :class:`StorageBusy` when another app holds it)."""
    from . import livezip

    root = Path(vault_root) if vault_root is not None else vault_dir()
    extra: list[tuple[str, bytes, int]] = []
    if include_storage and (root / _storage.STORAGE_DIR).is_dir():
        try:
            extra = _storage.read_items(root)
        except StoreError:
            extra = []                          # not a vault the storage can be in
        except OSError as exc:
            raise LiveZipError(f"The storage could not be read ({exc.strerror or exc}).",
                               refused=False) from exc
    return livezip.zip_live_folders(folders, dest_zip, vault_root=root,
                                    live_roots=live_save_dirs(), progress=progress,
                                    replace=replace, storage=extra)


def storage_dir(vault_root: str | Path | None = None, *, create: bool = True) -> Path:
    """The asset storage of the vault at ``vault_root`` (None: :func:`vault_dir`):
    ``<vault>/asset-storage/``, made if missing (``create``). An app parks each item there as
    one file, ``<id>.json``, written as ``<id>.json.part`` and renamed into place, and deletes
    it to take it out, always inside :func:`storage_lock`. The vault never reads inside the
    files, never scans the folder as saves, and never thins or deletes from it, except when the
    user puts an older copy back (:func:`restore_storage`). Raises :class:`StoreUnavailable`
    (no vault there) or :class:`StoreNotUpgraded` (a vault not yet opened by NMS Save Vault
    0.4 or later)."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return _storage.storage_dir(root, create=create)


def storage_summary(vault_root: str | Path | None = None) -> StorageSummary:
    """``(count, last_change)``: how many items (``.json`` files) the storage holds, and when it
    last changed (UTC; None when there is no storage yet). A few file stats, no reading, no
    lock."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return _storage.summary(root)


@contextmanager
def storage_lock(vault_root: str | Path | None = None, *,
                 timeout: float = 10.0) -> Iterator[None]:
    """Hold the storage's lock: every write and delete in :func:`storage_dir`, every copy and
    every restore of it hold it, so a copy never catches half a change. Not the vault's lock:
    holding it never blocks a backup of the saves. Raises :class:`StorageBusy` after
    ``timeout`` seconds. Keep it short, and call nothing else of this module inside it."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    with _storage.lock(root, timeout=timeout):
        yield


def copy_storage(vault_root: str | Path | None = None, *, label: str = "") -> StorageCopy | None:
    """A dated copy of the storage into the vault now (``label`` names it), as each full
    backup makes one; None when it did not change since the last copy, or holds nothing and
    never did. Raises :class:`StorageBusy` or :class:`StorageError`."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return _storage.make_copy(root, label=label, why="backup").copy


def storage_copies(vault_root: str | Path | None = None) -> list[StorageCopy]:
    """Every dated copy of the storage in the vault, newest first."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return _storage.copies(root)


def restore_storage(vault_root: str | Path | None, copy_id: str) -> StorageRestore:
    """Put the copy ``copy_id`` back: the storage then holds exactly the files it held. The
    storage as it was goes into a copy first (``before``), so restoring that copy undoes this.
    Every file is checked in the vault before anything changes. Raises :class:`StorageBusy` or
    :class:`StorageError`."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return _storage.restore(root, copy_id)


def move_vault(src_root: str | Path | None, dest_root: str | Path, *,
               progress: Callable[[int, int], None] | None = None,
               update_pointer: bool = True) -> VaultMove:
    """Move the whole vault at ``src_root`` (None: :func:`vault_dir`) into ``dest_root``, an
    empty folder or a new one: the version store, the history, the catalog, the asset storage
    and its copies. Under every lock of the vault, each file is copied beside the destination,
    written through to the disk and read back; only when all are there does the copy take the
    destination's name, so a move stopped part way leaves the vault as it was. Then, with
    ``update_pointer``, NMS Save Vault's settings and the pointer other apps read name the new
    folder (both apps follow the vault); last the old folder is removed, and a file that cannot
    be is left and named in :attr:`VaultMove.left_behind`. Refused (:class:`VaultMoveError`,
    ``refused``; nothing written): no vault in store mode there, a destination that is not an
    empty folder, one inside the vault or holding it, inside a live save folder, the vault busy,
    NMS Save Vault running. ``progress(done, total)`` after each file; run it on a worker
    thread. Call :func:`set_app` first."""
    if current().name == VAULT:
        raise ValueError("name the app with set_app() before writing")
    from . import vaultmove

    root = Path(src_root) if src_root is not None else vault_dir()
    return vaultmove.move_vault(root, dest_root, live_roots=live_save_dirs(), progress=progress,
                                repoint=update_pointer, me=current().name)


def game_running() -> bool | None:
    """Whether No Man's Sky runs on this machine now: True, False, or None when it cannot be
    told. While it is not False, an app shows the saves but changes nothing (a write is
    refused then anyway)."""
    return safety.is_game_running()


def vault_stamp(vault_root: str | Path | None = None) -> tuple[int, ...]:
    """A token that changes whenever anything is recorded in the vault at ``vault_root``
    (default :func:`vault_dir`) by any app: a version kept or removed, an operation and its
    checks, the history, notes, damage found, the format. A few file stats, no reading: poll
    it every few seconds and when the window gets focus, and refresh when it differs.
    Compare tokens with ``==`` only; what is in one can change in any release."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    organizer = root / orgstore.DIRNAME
    store = versionstore.store_root(root)
    catalog = Vault(root, read_only=True)
    paths = (store / versionstore.FORMAT_NAME, store / versionstore.ENTRIES,
             store / versionstore.STATE / DAMAGE_JSON,
             organizer / orgstore.HEADER, organizer / orgstore.JOURNAL, organizer / orgstore.NOTES,
             organizer / orgstore.LINEAGE, organizer / OPS, catalog.catalog_path,
             catalog.oplog_path, root / _storage.STORAGE_DIR,
             _storage.history_dir(root) / _storage.COPIES)
    out: list[int] = []
    for path in paths:
        try:
            st = os.stat(safety.long_path(path))
            out += (st.st_size, st.st_mtime_ns, st.st_ino)
        except OSError:
            out += (-1, -1, -1)
    return tuple(out)


def platform_of(folder: str | Path) -> str:
    """``"steam"`` or ``"xbox"`` (:data:`PLATFORMS`): how the saves in ``folder`` are laid
    out."""
    return savedir.platform_of(folder)


def scan_save_dir(folder: str | Path) -> SaveDirView:
    """The slots and saves of a save folder of any platform. Only reads."""
    return savedir.scan_any(folder)


def read_member(member: MemberView) -> DecodedSave:
    """Decode one save (a slot's A or B member) from disk. ``root`` of the result holds the
    save's JSON; walk it with :func:`get` and :func:`contexts_of`. Raises ``OSError`` when
    the file cannot be read and :class:`SaveDecodeError` when it is damaged."""
    hint = member.info.size_decompressed if member.info is not None else None
    return decode_save(Path(member.data_path).read_bytes(), bare_size_hint=hint or None)


def save_text(data: bytes) -> bytes:
    """The JSON text of a save data file (a current container), without its NUL: the text
    the edits of :meth:`LiveSession.plan_edit` name their places in. Raises
    :class:`EditRefused` for a container this core does not edit (an old one)."""
    return saveedit.body_of(data)


def edit_text(text: bytes, edits: Sequence[Replace | Remove | Insert | AddMember] | Steps
              ) -> bytes:
    """``text`` (:func:`save_text`) with ``edits`` made and proven, as a write makes them;
    nothing is written. An app that holds changes before writing them shows each with
    :func:`parse_text`, then writes them all as :class:`Steps`. Raises :class:`PatchRefused`
    (or ``TypeError`` for a step that is not a sequence of edits)."""
    return savepatch.apply_steps(text, savepatch.as_steps(edits))


def edit_text_parts(text: bytes, edits: Sequence[Replace | Remove | Insert | AddMember] | Steps
                    ) -> tuple[bytes, tuple]:
    """:func:`edit_text`, and what each batch changed: ``(new_text, parts)``, one
    ``(where, tree)`` per batch, in order. ``tree`` is the parsed value at ``where`` after that
    batch; the rest of the text is byte-for-byte what it was. So
    ``root_with_parts(parse_text(text), parts)`` reads exactly as ``parse_text(new_text)``, at
    the cost of the changed parts only (an app holding changes shows each without parsing the
    whole save again; NMS Savecraft, 2026-12-26). ``where`` is a path of field names and array
    indices, as in an edit; ``()`` means ``tree`` is the whole new root. A part is always
    given, also for a batch proven before (then the part alone is parsed). An empty batch
    changes nothing and gives no part. Raises as :func:`edit_text` does."""
    parts = []
    for batch in savepatch.as_steps(edits):
        text, where, tree = savepatch.apply_with_part(text, batch)
        if where or tree is not None:
            parts.append((tuple(where), tree))
    return text, tuple(parts)


def root_with_parts(root: dict, parts: Sequence[tuple]) -> dict:
    """``root`` (the parsed text :func:`edit_text_parts` started from) with each part it gave
    put in place, in order: the parsed edited text. Containers on the way are copied, the rest
    is shared; ``root`` itself is left as it is."""
    for where, tree in parts:
        root = savepatch.with_part(root, where, tree)
    return root


def parse_text(text: bytes) -> dict:
    """The root of a save's JSON text, as :func:`decode_save` gives it (``DecodedSave.root``).
    Raises :class:`SaveDecodeError` when it does not parse."""
    return savejson.parse_text(text)


def owner_time(base: object) -> int | None:
    """When the owner block of the base record ``base`` was made (``Owner.TS``, unix
    seconds), or None: a time, never an id or a name (the rest of the block stays closed to
    :func:`get`). It ties an old corvette interior to its corvette by time."""
    return privacy.owner_time(base)


def player_name(root: dict, platform: str) -> str | None:
    """The name of the save's own player (the decoded save ``root``), as the game stamped it on
    their records, or None when none carries one. ``platform`` is the save's: "steam", "gog",
    "xbox", or the game's code for it ("ST", "GX", "XB"); another value raises ``ValueError``.
    For display only, as the game puts it in a title's %NAME%: never keep it (in a file, a
    cache or an index), as the core keeps it nowhere."""
    codes = privacy.NAME_PLATFORMS
    if platform not in codes and platform not in codes.values():
        raise ValueError(f"platform {platform!r} is not one of {(*codes, *codes.values())}")
    return privacy.player_name(root, codes.get(platform, platform))


def read_account(folder: str | Path) -> dict | None:
    """The account data of the save folder ``folder`` (settings and the rewards unlocked for
    the whole account: ``UserSettingsData`` ``UnlockedSpecials``, ...), read now, as a decoded
    root to read with :func:`get`: a Steam (or GOG) folder's account file, an Xbox (Game Pass)
    account's AccountData record; None when there is none to read (no file or record,
    unreadable data)."""
    return accountdata.read(folder, platform_of(folder))


def rehomed(entry: object, target: dict, context: str = "base", *,
            platform: str | None = None) -> bytes:
    """The base record ``entry`` of another save (a corvette's layout; also a settlement
    state, owned by its owner block the same way) as :func:`dumps` writes
    it, made the player's of the decoded save ``target``: its owner ids (``Owner``: UID, LID,
    USN, PTK) become the ones the target's own bases carry most, in ``context`` ("base", the
    main game, or "expedition"), else in its other game; of those, the ones of the target's
    ``platform`` ("steam", "xbox") first (a cross-save player keeps bases of both); when it
    was made (``Owner.TS``)
    stays, and who last edited it, when set, is cleared. The ids never leave the core: the
    bytes go into an edit as they are. Raises :class:`EditRefused` for what is not a base
    record and for a target with no base of its player's to take the owner from."""
    if not (privacy.is_base(entry) or privacy.is_settlement(entry)):
        raise EditRefused("that is not a base record")
    owner = privacy.save_owner(_player_states(target, context),
                               privacy.PLATFORM_CODES.get(platform or ""))
    if owner is None:               # as owned() does (REVIEW_CORE CORE-04)
        owner = privacy.player_owner(
            target, privacy.NAME_PLATFORMS.get(platform, "") if platform else None)
    if owner is None:
        raise EditRefused("that save has no base of its player's to take the owner from")
    return dumps(privacy.rehome(entry, owner))


def owned(entry: object, target: dict, context: str = "base", *, made: int,
          platform: str | None = None) -> bytes:
    """A base record that carries no ownership data (a corvette's layout from a file, a base
    parked by NMS Savecraft: no ``Owner`` block, no field of the deny list) as :func:`dumps`
    writes it, made the player's of the decoded save ``target`` as :func:`rehomed` makes one:
    it gets the owner block of the target's own base whose owner :func:`rehomed` takes, made at
    ``made`` (unix seconds, ``Owner.TS``), and that base's other ownership fields, empty. A
    target with no base of its player's gives the owner of its own player's record instead
    (``UsedDiscoveryOwnersV2``: of the target's ``platform``, or the only one when that is
    None); on Xbox and GOG with the LID of the player's newest discovery or settlement. The
    ids never leave the core. Raises :class:`EditRefused` for what is not such a record and
    for a target with no owner to give (no base of its player's, and no player record, or on
    Xbox and GOG no discovery or settlement of the player's that carries a LID)."""
    if not privacy.is_typed(entry):
        raise EditRefused("that is not a base record")
    if privacy.has_denied(entry):
        raise EditRefused("that record carries ownership data")
    if isinstance(made, bool) or not isinstance(made, int) or made < 0:
        raise ValueError("made is a time in unix seconds")
    psds = _player_states(target, context)
    prefer = privacy.PLATFORM_CODES.get(platform or "")
    owner, template = privacy.save_owner(psds, prefer), privacy.owner_base(psds, prefer)
    if owner is not None and template is not None:
        return dumps(privacy.owned(entry, template, owner, made))
    ptk = privacy.NAME_PLATFORMS.get(platform, "") if platform else None
    player = privacy.player_owner(target, ptk)
    if player is None:
        raise EditRefused("that save has no base of its player's to take the owner from")
    return dumps(privacy.owned_new(entry, player, made))


def _player_states(target: dict, context: str) -> list:
    """The target's PlayerStateData: of ``context`` first, then of its other game."""
    outer = {"base": "BaseContext", "expedition": "ExpeditionContext"}
    if context not in outer:
        raise ValueError(f"context {context!r} is not 'base' or 'expedition'")
    order = [context] + [c for c in outer if c != context]
    flat = get(target, "PlayerStateData")
    return [flat] if isinstance(flat, dict) else [get(target, outer[c], "PlayerStateData")
                                                  for c in order]


def known_game_version(member: MemberView, *, platform: str) -> bool:
    """The save may be written: its meta reads and its meta format is one this core knows.
    Since the owner's rule of 2026-12-04, a game version this core was not tested
    with - older than 7.00 or newer than the newest it knows - may be written too, and every
    write of it carries the warning ``UNTESTED_OLDER`` or ``UNTESTED_NEWER``
    (:func:`game_version_status` says which). False - an unreadable or invalid meta, a newer
    meta format: may be shown but never written. ``platform`` is the folder's
    (:func:`platform_of`); another value raises ``ValueError``. A save in GOG's folder is
    judged by the version GOG's game knows."""
    if platform not in PLATFORMS:
        raise ValueError(f"platform {platform!r} is not one of {PLATFORMS}")
    if not member.valid:
        return False
    return game_version_status(platform, member.info.meta_format, member.info.base_version,
                               account_key=Path(member.data_path).parent.name) != "unsupported"


def game_version_status(platform: str, meta_format: int, base_version: int, *,
                        account_key: str = "") -> str:
    """What this core says of a save's game version, from its meta fields alone (a vault
    version or an export, without a :class:`MemberView`): ``known`` (tested), ``older``
    (before 7.00, BaseVersion 4222) or ``newer`` (newer than the newest version this core
    knows) - each may be written, the last two with a warning - or ``unsupported`` (a newer
    meta format: never written). ``platform`` is ``steam`` or ``xbox``; ``account_key`` the
    folder's name, which makes GOG's folder (``DefaultUser``) judged by GOG's game. Going into
    another game than the one that wrote it, a save newer than the version this core knows
    that game has is refused by the plan (``GAME_TOO_OLD``)."""
    if platform not in PLATFORMS:
        raise ValueError(f"platform {platform!r} is not one of {PLATFORMS}")
    return gameversion.status(gameversion.guard_for(platform, account_key), meta_format,
                              base_version)


def playthrough_of(member: MemberView) -> str | None:
    """The save's playthrough id as the vault's history keys it (16 hex digits), from its
    meta; None when the meta does not carry one."""
    if not member.valid or not member.info.slot_identifier:
        return None
    try:
        return pid_from_id(member.info.slot_identifier)
    except ModelError:
        return None


def slot_of(folder: str | Path, slot: int) -> LiveTarget:
    """How the vault's history names slot ``slot`` (1-15) of the live save folder ``folder``.
    Its ``account_key`` is the folder's name, which holds the platform account id: never show
    it."""
    return LiveTarget(platform_of(folder), Path(folder).name, slot)


class VaultReader:
    """The vault's stored versions, to read. Nothing in the vault is written through it, not
    even a probe or a temporary copy."""

    def __init__(self, store: VersionStore) -> None:
        self._store = store

    @property
    def root(self) -> Path:
        return self._store.vault_root

    def entries(self) -> list[StoreEntry]:
        """Every stored entry (a backup, snapshot, import ...), with its files and members."""
        return self._store.entries()

    def entry(self, entry_id: str) -> StoreEntry:
        """One entry by id; ``StoreError`` when there is none (or not any more: the user may
        thin the vault in another window)."""
        return self._store.entry(entry_id)

    def read_file(self, entry_id: str, path: str) -> bytes:
        """One file of an entry (``path`` as in ``StoreEntry.files``), checked against its
        hash; ``StoreError`` when the entry or its stored copy is gone (thinned meanwhile)."""
        return self._store.read_file(entry_id, path)


def open_vault(vault_root: str | Path | None = None, *,
               live_roots: Sequence[Path] | None = None) -> VaultReader:
    """Open the vault's stored versions to read. ``vault_root`` defaults to
    :func:`vault_dir`. Raises :class:`StoreUnavailable`, :class:`StoreNotUpgraded` or
    :class:`StoreTooNew` (all :class:`StoreError`)."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    return VaultReader(VersionStore.open(root, lock=vault_lock(root), live_roots=live_roots,
                                         read_only=True))


class VaultHistory:
    """What every app did to the live slots, as the vault's journal records it, to read.
    Apps are named as :func:`set_app` names them (``"nms-savecraft"``, ``"nms-save-vault"``).
    A snapshot: open it again to see later changes."""

    def __init__(self, state, ops: Mapping | None = None) -> None:
        self._state = state
        self._ops = ops or {}

    def changes_by(self, app: str) -> list[AppChange]:
        """Every operation ``app`` ran on a live slot that went through, oldest first."""
        return provenance.changes_by(self._state, app)

    def account_changes_by(self, app: str) -> list[AccountChange]:
        """Every write ``app`` made to an account's data that went through (an unlock, or the
        undo of one), oldest first: they name no slot, so :meth:`changes_by` has none."""
        return _account.changes_by(self._ops, app)

    def made_by(self, app: str) -> set[str]:
        """The versions (sha256 of a save's data) ``app``'s operations wrote new content into:
        an edit's output, never a copy."""
        return provenance.made_by(self._state, app)

    def touched_by(self, app: str) -> set[str]:
        """The versions ``app`` made and every version the game saved from one of them."""
        return provenance.touched_by(self._state, app)

    def last_before(self, app: str, *, slot: LiveTarget | None = None,
                    playthrough: str | None = None) -> Before | None:
        """The newest pair of a playthrough before ``app`` changed it, that ``app`` had not
        touched, and where the vault kept it: of ``playthrough`` (:func:`playthrough_of`); of
        the playthrough ``slot`` holds now (:func:`slot_of`), else what that slot held before
        ``app`` wrote it; or the newest of all. None when there is none."""
        return provenance.last_before(self._state, app, target=slot, pid=playthrough)


def open_history(vault_root: str | Path | None = None) -> VaultHistory:
    """Read the vault's journal. Nothing is written. ``vault_root`` defaults to
    :func:`vault_dir`; a vault without a journal has an empty history."""
    root = Path(vault_root) if vault_root is not None else vault_dir()
    if not root.is_dir():
        raise StoreUnavailable("The vault is not reachable.")
    return VaultHistory(Journal(OrganizerStore(root, create=False, read_only=True), {}).replay(),
                        read_ops_at(orgstore.store_root(root) / OPS))


# --- thinning the vault ------------------------------------------------------------------------


def run_thin(vault_root: str | Path, plan: ThinPlan, chosen_ids: Iterable[str], *,
             progress: Callable[[ThinProgress], None] | None = None,
             cancel: threading.Event | None = None) -> ThinResult:
    """Delete the entries of ``plan`` (:func:`plan_thin`) the user left ticked, ``chosen_ids``,
    after showing every one: re-planned under the vault lock first, so one pinned, noted or
    needed since stays (:attr:`ThinResult.left` says why). ``cancel`` stops between entries.
    Raises :class:`ThinError` (``busy``: another app writes the vault or the live saves;
    ``blocked``, ``damaged``) or a :class:`StoreError` (the vault read-only, unreachable)."""
    return _thinning.run_thin(vault_root, plan, chosen_ids, progress=progress, cancel=cancel)


def finish_thinning(vault_root: str | Path) -> ThinResult | None:
    """At an app's start: finish a run of thinning that was interrupted (None when none was).
    Raises as :func:`run_thin` does."""
    return _thinning.finish_thinning(vault_root)


# --- an edit of a live save, and its undo ---------------------------------------------------

#: How much a :class:`Notice` matters: ``"confirm"``, the user must agree first; ``"block"``,
#: the write cannot be made.
SEVERITIES: tuple[str, ...] = typing.get_args(Severity)

#: What a write can end as (:attr:`WriteResult.status`).
WRITE_STATUSES: tuple[str, ...] = typing.get_args(typing.get_type_hints(OpOutcome)["status"])


@dataclass(frozen=True)
class Notice:
    """One thing a plan or a write tells the user: a stable ``code``, how much it matters
    (one of :data:`SEVERITIES`) and one plain sentence to show."""

    code: str
    severity: str
    text: str


def _notices(warnings) -> tuple[Notice, ...]:
    return tuple(Notice(w.code, w.severity, w.text) for w in warnings)


#: What NMS Save Vault asks its user about but an app's write is refused for: an app writes
#: only while the game is known to be closed.
_APP_BLOCKS = frozenset({"GAME_STATE_UNKNOWN"})


class WritePlan:
    """A write planned and not yet made. Show :attr:`outcome` and :attr:`warnings`, ask the
    user about each of :attr:`confirmations`, then hand the plan back to
    :meth:`LiveSession.write` as it is."""

    def __init__(self, plan: PlacePlan) -> None:
        self._plan = plan

    @property
    def outcome(self) -> str:
        """What the write does, in one line."""
        return self._plan.outcome

    @property
    def warnings(self) -> tuple[Notice, ...]:
        return _notices(w for w in self._plan.warnings if w.code not in _APP_BLOCKS)

    @property
    def confirmations(self) -> frozenset[str]:
        """The codes of the warnings the user must agree to; pass those they agreed to as
        ``confirmed``."""
        return frozenset(self._plan.confirmations) - _APP_BLOCKS

    @property
    def blocked(self) -> tuple[Notice, ...]:
        """Why the write cannot be made; empty when it can. Whether the game runs must be
        known: when it cannot be told, the write is blocked."""
        return _notices((*self._plan.blocked,
                         *(w for w in self._plan.warnings if w.code in _APP_BLOCKS)))

    @property
    def made(self) -> tuple[str, ...]:
        """The versions with new content the write puts in the slot (an edit's output)."""
        return self._plan.made

    @property
    def undoes(self) -> str | None:
        """The operation this plan undoes, or None."""
        return self._plan.undo_of


@dataclass(frozen=True)
class WriteResult:
    """What a write did; ``status`` is one of :data:`WRITE_STATUSES`: ``"done"``;
    ``"refused"`` (nothing was written: ``code`` says why, e.g. ``GAME_RUNNING`` or ``BUSY``);
    ``"stale"`` (the slot changed since the plan, the game or another app saved: nothing was
    written, plan the edit again from the slot as it is now); ``"rolled_back"`` (the write
    failed and the slot is as it was); ``"failed"``. ``op_id`` names the operation, to undo
    it (:meth:`LiveSession.plan_undo`)."""

    op_id: str | None
    status: str
    text: str
    code: str | None
    warnings: tuple[Notice, ...]
    undo: str | None              # what its undo would do, when it can be undone


@dataclass(frozen=True)
class Interrupted:
    """A write that stopped part-way (the app or the machine went down): until it is
    finished or put back, no write starts on that save folder. ``recommended`` is one of
    ``choices`` (``"forward"``: finish it, ``"back"``: put the slot back, ``"leave"``), or
    ``"none"`` when there is nothing to choose here (``text`` says why)."""

    op_id: str
    app: str                      # the app that made it (:func:`set_app`'s name)
    text: str
    recommended: str
    choices: tuple[str, ...]


def _app_of_op(rec) -> str:
    """The app that started an operation, as its ``preparing`` event names it; ``unknown``
    when the journal does not say (never taken for this app)."""
    preparing = next((e for e in rec.events if e.get("event") == "preparing"), None) \
        if rec is not None else None
    return app_of(preparing.get("app") if preparing is not None else None)


def _result(out: OpOutcome) -> WriteResult:
    return WriteResult(out.op_id, out.status, out.outcome, out.code, _notices(out.warnings),
                       out.undo.label if out.undo is not None else None)


class UnlockPlan:
    """What :meth:`LiveSession.plan_unlock` plans: the (list, id) pairs it adds to the
    account's data, and why it cannot be written (``blocked``)."""

    def __init__(self, plan: AccountPlan) -> None:
        self._plan = plan

    @property
    def adds(self) -> tuple[tuple[str, str], ...]:
        return self._plan.adds

    @property
    def removes(self) -> tuple[tuple[str, str], ...]:
        """What an undo (:meth:`LiveSession.plan_unlock_undo`) takes out: (list, id) pairs."""
        return self._plan.removes

    @property
    def undoes(self) -> str | None:
        """The unlock this plan undoes, or None."""
        return self._plan.undo_of

    @property
    def blocked(self) -> tuple[Notice, ...]:
        return _notices(self._plan.blocked)

    @property
    def confirmations(self) -> frozenset[str]:
        return frozenset()              # nothing to agree to: the game is known closed


class LiveSession:
    """Writes to the live saves, made as NMS Save Vault makes them: what the slot held is kept
    in the vault first, the write is journaled and checked, rolled back when it fails, and
    can be undone. One write at a time across every app sharing the vault; never while the
    game runs. Every record names the app :func:`set_app` named. Made by :func:`open_live`."""

    def __init__(self, make: Callable[[], OpContext]) -> None:
        self._make = make
        self._ctx: OpContext | None = make()

    def refresh(self) -> None:
        """See the saves, the vault and NMS Save Vault's settings as they are now.
        :meth:`write` does it after every write; call it when the game or another app may
        have written since."""
        self._ctx = None
        self._ctx = self._make()

    def _now(self) -> OpContext:
        if self._ctx is None:                   # a refresh after a write did not go through
            self.refresh()
        return self._ctx

    def plan_edit(self, slot: LiveTarget,
                  edits: Sequence[Replace | Remove | Insert | AddMember] | Steps,
                  *, what: str, expected: str | None = None) -> WritePlan:
        """The plan to put the save ``slot`` (:func:`slot_of`) loads back with ``edits`` made,
        each proven: the edited save reads back as the original with exactly those changes.
        Every field name in an edit is a readable one. ``what`` says what the edit does, for
        the vault's label ("rename ship 'Ark'"). ``expected``: the SHA-256 of the save data the
        edits were made from; when the slot loads another version now, the edit is refused
        (its places mean other things there). The edited version is kept in the vault before
        this returns. Steam and Xbox (Game Pass) slots alike; an Xbox edit is written with the
        game's second copy (xgs) of the slot. Raises :class:`EditRefused` (a save this core
        does not edit: a newer game, an old container; or one that cannot be written now: the game
        running, an interrupted write waiting), :class:`PatchRefused` (an edit that cannot
        be made exactly), :class:`TargetError` (a slot no write may use) or a
        :class:`StoreError` (the vault busy with another app's write, or unreachable).
        ``edits`` may be :class:`Steps`: changes the app held, each batch made in turn."""
        ctx = self._now()
        return WritePlan(plan_edit(ctx, _canonical(ctx, slot), savepatch.as_steps(edits),
                                   what=what, expected=expected))

    def plan_edits(self, edits: Sequence[tuple[LiveTarget,
                                               Sequence[Replace | Remove | Insert | AddMember] | Steps,
                                               str | None]], *, what: str,
                   slot_whats: Sequence[str] | None = None) -> WritePlan:
        """The plan to edit several slots as one write (a move between two saves takes
        from one and puts into the other): ``edits`` holds (slot, its edits, the SHA-256 of
        the version they were made from or None), each as for :meth:`plan_edit`. All are kept
        in the vault first, written together, rolled back together when one fails, and
        undone together. ``slot_whats`` labels each slot's edited version in the vault (the
        source of a move "moved out", its target "moved in"; default ``what``). The slots are
        written in the order given, and undone in the reverse order. A crash between two of
        them leaves the ones before it written: list the slot that receives first, so that
        such a crash can only leave a copy in both, never in neither. When the game then
        saves one of them, the write can only be left as it is (it is not put back slot by
        slot). On Xbox the slots of one account go in with one index write: all or none.
        The slots are all Steam or all Xbox: a change across the two is refused. Raises as
        :meth:`plan_edit` does."""
        ctx = self._now()
        return WritePlan(plan_edits(ctx, [(_canonical(ctx, t), savepatch.as_steps(e), x)
                                          for t, e, x in edits],
                                    what=what, slot_whats=slot_whats))

    def plan_duplicate(self, source: LiveTarget, target: LiveTarget, *, what: str,
                       expected: str | None = None) -> WritePlan:
        """The plan to put a copy of the save ``source`` loads into the empty slot ``target``
        as a new playthrough (game-data research): a new random playthrough id
        (``SaveUniversalId``, in the save and both metas), ``MultiplayerLobbyID`` 0, nothing
        else changed. The copy is kept in the vault before this returns. Raises as
        :meth:`plan_edit` does, and :class:`EditRefused` for a slot that is not empty or a
        save with no playthrough id."""
        ctx = self._now()
        return WritePlan(plan_duplicate(ctx, _canonical(ctx, source), _canonical(ctx, target),
                                        what=what, expected=expected))

    def slot_at(self, folder: str | Path, slot: int) -> LiveTarget | None:
        """How this session names slot ``slot`` of exactly the save folder ``folder``: the
        slot to plan a change to a save read from there. None when the session holds no such
        folder. Two folders can share a name (a copy, a second Proton prefix), and
        :func:`slot_of` names a slot by its folder's name alone: the one NMS Save Vault
        lists."""
        ctx = self._now()
        here = _key(folder)
        for source, ref in zip(ctx.sources, live_refs(list(ctx.sources))):
            if source.role == state.ROLE_LIVE and _key(source.path) == here:
                return ref.target(slot)
        return None

    def folder_of(self, slot: LiveTarget) -> Path | None:
        """The live save folder this session writes for ``slot``; None when it writes none.
        Two folders can share a name (a Steam folder NMS Save Vault lists and another found
        on this machine), and a slot is named by its folder's name: before it writes, an app
        checks that this is the folder it read the save from."""
        try:
            return Path(resolve_target(self._now(), slot).folder)
        except TargetError:
            return None

    def plan_undo(self, op_id: str) -> WritePlan:
        """The plan that puts back what this app's operation ``op_id`` replaced; a plan that
        says why (:attr:`WritePlan.blocked`) when it cannot be undone (an unknown ``op_id``
        too). Raises :class:`EditRefused` for an operation another app made."""
        ctx = self._now()
        rec = read_ops(ctx).get(op_id)
        if rec is not None and _app_of_op(rec) != current().name:
            raise EditRefused("that operation was not made by this app; undo it in the app "
                              "that made it")
        return WritePlan(plan_undo(ctx, op_id))

    def write(self, plan: WritePlan, confirmed: Iterable[str] = ()) -> WriteResult:
        """Make ``plan``'s write. Raises :class:`ConfirmationRequired` when ``confirmed`` lacks
        a code of :attr:`WritePlan.confirmations`, and :class:`TargetError` for a slot no write
        may use; every other result is a :class:`WriteResult`. NMS Save Vault's settings are
        read again first, as for every write it makes itself."""
        self.refresh()
        held = [w for w in plan._plan.warnings if w.code in _APP_BLOCKS]
        if held:            # an app writes only with the game known to be closed
            return WriteResult("", "refused", held[0].text, held[0].code, (), None)
        out = execute(self._ctx, plan._plan, frozenset(confirmed) - _APP_BLOCKS)
        self._after_write()
        return _result(out)

    def plan_unlock(self, folder: str | Path, unlocks: Mapping[str, Sequence[str]], *,
                    what: str) -> UnlockPlan:
        """The plan to add reward ids to the account data of the save folder ``folder``
        (``unlocks``: a list of :data:`UNLOCK_LISTS` -> the ids, as the game keeps them), so
        the game offers them to every save of that account. Ids it holds already are left
        out. Steam and Xbox (Game Pass) accounts alike; an Xbox account's is written with the
        game's second copy (xgs), and waits while Xbox may be syncing (``XBOX_SYNC_BUSY``).
        Raises ``ValueError`` for a list or an id no app may add and
        :class:`TargetError` for a folder this session holds none of or no write may use."""
        slot = self.slot_at(folder, 1)
        if slot is None:
            raise TargetError("UNKNOWN_ACCOUNT", "this session holds no such save folder")
        return UnlockPlan(plan_unlock(self._now(), slot.ref, unlocks, what=what))

    def plan_unlock_undo(self, op_id: str) -> UnlockPlan:
        """The plan that undoes this app's unlock ``op_id`` (:meth:`plan_unlock`): the ids it
        added that the account still holds are taken out, and nothing else; written with
        :meth:`write_account`. A plan that says why (``blocked``) when there is nothing to undo
        (an unknown op, one that is not an unlock, or ids gone since). Raises
        :class:`EditRefused` for an unlock another app made, and :class:`TargetError` for an
        account no write may use."""
        ctx = self._now()
        rec = read_ops(ctx).get(op_id)
        if rec is not None and _app_of_op(rec) != current().name:
            raise EditRefused("that operation was not made by this app; undo it in the app "
                              "that made it")
        return UnlockPlan(plan_unlock_undo(ctx, op_id))

    def write_account(self, plan: UnlockPlan, confirmed: Iterable[str] = ()) -> WriteResult:
        """Write ``plan``, as a save's write is made: the game known closed, the folder kept in
        the vault first (the account data with it), journaled, checked; a write that stops
        part-way is offered by :meth:`interrupted` (put back from the vault). Every result is
        a :class:`WriteResult` (``"stale"``: the account data changed since the plan)."""
        self.refresh()
        out = write_unlock(self._ctx, plan._plan, frozenset(confirmed) - _APP_BLOCKS)
        self._after_write()
        return _result(out)

    def interrupted(self) -> list[Interrupted]:
        """Writes that stopped part-way and wait for a choice (those that can be finished
        without one are finished here). Another machine's are listed too, with no choices:
        they are resolved on that machine. Empty while a write runs."""
        ctx = self._now()
        ops = read_ops(ctx)
        out = []
        for item in pending_recovery(ctx):
            out.append(Interrupted(item.op_id, _app_of_op(ops.get(item.op_id)), item.text,
                                   item.recommended,
                                   tuple(item.choices)))
        self._after_write()
        return out

    def settled(self) -> list[str]:
        """What recovery settled by itself in this session's vault since the last call (an
        operation cut off before it changed anything, ended; one cut off after it was all
        written, finished), each said once: show them after :meth:`interrupted`, so nothing is
        settled in silence (GGF 2026-11-28)."""
        return take_settled(self._now())

    def resolve(self, op_id: str, choice: str, confirmed: Iterable[str] = ()) -> WriteResult:
        """Finish (``"forward"``), put back (``"back"``) or leave (``"leave"``) an
        :class:`Interrupted` write, as the user chose: one of its ``choices``, else
        ``ValueError``."""
        ctx = self._now()
        offered = next((i.choices for i in pending_recovery(ctx) if i.op_id == op_id), ())
        if choice not in offered:
            raise ValueError(f"{choice!r} is not offered for that write")
        # never agreed for the user: an app writes only with the game known to be closed
        try:
            out = resolve_recovery(ctx, op_id, choice, frozenset(confirmed) - _APP_BLOCKS)
        except (orgstore.StoreBusy, orgstore.StoreReadOnly, OSError) as exc:
            # the vault could not record a step: the write stays open, offered again
            self._after_write()
            return WriteResult(op_id, "refused", f"The vault is busy or cannot be written "
                               f"now ({exc}). Try again in a moment.", "BUSY", (), None)
        self._after_write()
        return _result(out)

    def _after_write(self) -> None:
        try:
            self.refresh()
        except Exception:  # noqa: BLE001 - the write's result stands; the next call retries
            log.warning("the live session could not be refreshed after a write", exc_info=True)
            self._ctx = None


def _canonical(ctx: OpContext, slot: LiveTarget) -> LiveTarget:
    """``slot`` under the name the session gives its folder (an app may name it by its name
    alone, :func:`slot_of`): the vault journals a write under that name, so its undo finds
    the same folder however the folders of that name change later (review M6-1). A slot that
    names no folder is left as given (planning it says why)."""
    return canonical(ctx, slot)


def _key(path: str | Path) -> str:
    """One spelling per folder: links, junctions, short names and substituted drives
    resolved, case folded."""
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except (OSError, RuntimeError):
        return os.path.normcase(os.path.abspath(path))


def _sources(live_dirs: Sequence[Path] | None, host: hostmod.Host) -> list[state.Source]:
    """The live folders a session uses. With NMS Save Vault's settings: its live folders as
    it lists them (so both apps name every slot alike), then the extra folders it lacks
    (``live_dirs``, else the ones found on this machine). A folder any of its settings files
    switches off, marks read-only or keeps as a backup source is only read. An extra folder
    of a name one of its folders has is used only when the app gave it (``live_dirs``): it
    is told apart by its path (:meth:`LiveSession.slot_at`), and its folder keeps the name
    NMS Save Vault gives its slots."""
    settings = state.vault_settings(host)
    configured = [s for st in settings for s in st.sources]
    off = {_key(s.path) for s in configured
           if not s.enabled or not s.writable or s.role != state.ROLE_LIVE}
    base = list(settings[0].live_sources) if settings else []
    # the session's own folders, besides NMS Save Vault's: each named by its path (M6-1)
    extra = [replace(s, origin=state.ORIGIN_APP) for s in (
        [_ad_hoc(Path(d)) for d in live_dirs] if live_dirs is not None
        else discover.discover_live_sources())]
    known = {_key(s.path) for s in base}
    vaults_names = {(s.platform == "xbox", Path(s.path).name.lower()) for s in base}
    out = list(base)
    for s in extra:
        if _key(s.path) in known:
            continue
        if live_dirs is None and (s.platform == "xbox", Path(s.path).name.lower()) in vaults_names:
            continue                    # found on this machine: NMS Save Vault does not use it
        known.add(_key(s.path))
        out.append(s)
    return [replace(s, writable=False) if _key(s.path) in off else s for s in out]


def open_live(vault_root: str | Path | None = None, *,
              live_dirs: Sequence[str | Path] | None = None) -> LiveSession:
    """A session that writes to the live saves through the vault at ``vault_root`` (default
    :func:`vault_dir`). ``live_dirs``: the save folders to use besides those NMS Save Vault's
    settings list; default every one found on this machine. Call :func:`set_app` first: a
    write is refused to an app that has not named itself. Raises :class:`StoreUnavailable`,
    :class:`StoreNotUpgraded` or :class:`StoreTooNew` when there is no vault there to write
    through, and ``ValueError`` when NMS Save Vault's settings cannot be read (what they
    switch off is then not known). A folder of ``live_dirs`` may have the name of another
    folder: name its slots with :meth:`LiveSession.slot_at`. The settings are read again at
    every refresh."""
    if current().name == VAULT:
        raise ValueError("name the app with set_app() before writing")
    root = Path(vault_root) if vault_root is not None else vault_dir()
    VersionStore.open(root, lock=vault_lock(root), live_roots=(), read_only=True)
    host = hostmod.Host.current()
    dirs = None if live_dirs is None else [Path(d) for d in live_dirs]
    mid = machine_id(host)

    def make() -> OpContext:
        organizer = Organizer(root, _sources(dirs, host), host=host,
                              game_running=safety.is_game_running)
        return context_for(organizer, host=host, machine_id=mid,
                           game_probe=safety.is_game_running)

    return LiveSession(make)
