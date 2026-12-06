"""Asset storage: a folder in the vault where an app parks single assets (NMS Savecraft's
storage: one file per item), and dated copies of it kept in the vault (GGF 2026-12-06).

Layout, beside the version store:

- ``<vault>/asset-storage/`` holds the items, one file each (``<id>.json``). The app that parks
  them writes and deletes them, each written under a temporary ``.part`` name and renamed into
  place, inside :func:`lock`. The core never reads inside them; it counts the ``.json`` files
  and copies every file. The vault never scans this folder as saves, never thins it, and never
  deletes from it except when the user restores an older copy (and then only after the current
  files went into a copy first).
- ``<vault>/asset-storage-history/`` keeps the copies: ``copies/<id>.json`` lists each copy's
  files by sha256, ``objects/<ab>/<sha256>`` holds each distinct file once, so a copy that
  repeats what an older one held costs nothing. A copy is made only when the storage changed
  since the last one. Nothing here is ever deleted.

One lock (``asset-storage-history/.lock``) keeps the parking app's writes, the copies and the
restores apart. It is not the vault's lock: holding it never blocks a backup of the saves.
"""
from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from . import appinfo, safety
from .store.errors import StoreNotUpgraded, StoreUnavailable
from .store.versionstore import vault_mode

log = logging.getLogger(__name__)

STORAGE_DIR = "asset-storage"
HISTORY_DIR = "asset-storage-history"
COPIES = "copies"
OBJECTS = "objects"
LOCK = ".lock"
FORMAT = 1
ITEM_SUFFIX = ".json"
LOCK_TIMEOUT = 30.0

_COPY_ID = re.compile(r"\d{8}-\d{6}(-\d{1,4})?")
_SHA = re.compile(r"[0-9a-f]{64}")


class StorageError(Exception):
    """A copy of the storage could not be made or put back; nothing was changed unless the
    text says so."""


class StorageBusy(StorageError):
    """The storage's lock was not free within the time given: another app is changing it.
    Nothing was changed."""


BUSY = ("The storage is busy: another app is changing it. Nothing was changed; try again in "
        "a moment.")


class StorageSummary(NamedTuple):
    """How many items the storage holds and when it last changed (UTC; None: no storage)."""
    count: int
    last_change: datetime | None


@dataclass(frozen=True)
class StorageFile:
    """One file of a copy: its name in the storage folder, size, sha256 and time."""
    name: str
    size: int
    sha256: str
    mtime_ns: int


@dataclass(frozen=True)
class StorageCopy:
    """A dated copy of the storage: ``id`` (also its file name), when it was made (UTC), the
    user's ``label``, the app that made it (``"<name> <version>"``), ``why`` it was made
    (``"backup"``, ``"restore"``: the storage as it was before an older copy was put back), and
    its files."""
    id: str
    made: datetime
    label: str
    app: str
    why: str
    files: tuple[StorageFile, ...]

    @property
    def items(self) -> int:
        return sum(1 for f in self.files if _is_item(f.name))

    @property
    def bytes(self) -> int:
        return sum(f.size for f in self.files)


@dataclass(frozen=True)
class CopyResult:
    """What :func:`make_copy` did: the ``copy`` it made, else why not (``skipped``)."""
    copy: StorageCopy | None
    skipped: str = ""


@dataclass(frozen=True)
class StorageRestore:
    """What :func:`restore` did: the copy put back (``restored``), the copy of the storage as
    it was just before (``before``; None when an older copy held exactly that already), and how
    many files were written and removed."""
    restored: str
    before: str | None
    written: int
    removed: int


SKIP_EMPTY = "it holds no items"
SKIP_SAME = "nothing changed since the last copy"


# --- where ----------------------------------------------------------------------------------------


def require_vault(vault_root: str | Path) -> Path:
    """``vault_root`` as a Path, when it is a vault in store mode."""
    root = Path(vault_root)
    if not root.is_dir():
        raise StoreUnavailable("The vault cannot be found: connect the drive it is on.")
    if vault_mode(root) != "store":
        raise StoreNotUpgraded("The vault is not ready for storage yet: open it in NMS Save "
                               "Vault once.")
    return root


def storage_dir(vault_root: str | Path, *, create: bool = True) -> Path:
    """The storage folder of the vault at ``vault_root``, made if missing (``create``)."""
    folder = require_vault(vault_root) / STORAGE_DIR
    if create:
        folder.mkdir(exist_ok=True)
    return folder


def history_dir(vault_root: str | Path) -> Path:
    return Path(vault_root) / HISTORY_DIR


@contextmanager
def lock(vault_root: str | Path, *, timeout: float = LOCK_TIMEOUT) -> Iterator[None]:
    """The storage's lock: every write to the storage folder, every copy and every restore
    holds it. Raises :class:`StorageBusy` when it is not free within ``timeout`` seconds. Not
    re-entrant."""
    history = history_dir(require_vault(vault_root))
    history.mkdir(exist_ok=True)
    with ExitStack() as stack:
        try:
            stack.enter_context(safety.exclusive_lock(history / LOCK, timeout=timeout))
        except safety.LockTimeout as exc:
            raise StorageBusy(BUSY) from exc
        yield


# --- what is in it --------------------------------------------------------------------------------


def _is_item(name: str) -> bool:
    return name.lower().endswith(ITEM_SUFFIX)


def _is_storage_file(path: Path) -> bool:
    """A file of the storage: a plain file directly in the folder, not a temporary one."""
    name = path.name
    if name.startswith(".") or name.lower().endswith(".part"):
        return False
    try:
        return path.is_file() and not safety.is_link(path)
    except OSError:
        return False


def files_of(folder: Path) -> list[Path]:
    """The storage's files, by name; none when the folder is missing."""
    try:
        return sorted((p for p in folder.iterdir() if _is_storage_file(p)), key=lambda p: p.name)
    except FileNotFoundError:
        return []


def summary(vault_root: str | Path) -> StorageSummary:
    """How many items the storage holds (its ``.json`` files) and when it last changed: the
    newest of the folder's own time (a file added or removed) and its files' times. Reads
    only; no lock."""
    folder = require_vault(vault_root) / STORAGE_DIR
    try:
        newest = folder.stat().st_mtime_ns
    except FileNotFoundError:
        return StorageSummary(0, None)
    count = 0
    for path in files_of(folder):
        try:
            newest = max(newest, path.stat().st_mtime_ns)
        except OSError:
            continue
        count += _is_item(path.name)
    return StorageSummary(count, datetime.fromtimestamp(newest / 1e9, timezone.utc))


def copies(vault_root: str | Path) -> list[StorageCopy]:
    """Every copy of the storage, newest first. A copy whose record cannot be read is left out
    (and logged)."""
    folder = history_dir(vault_root) / COPIES
    out: list[StorageCopy] = []
    try:
        paths = [p for p in folder.iterdir() if p.suffix == ".json" and _COPY_ID.fullmatch(p.stem)]
    except FileNotFoundError:
        return []
    for path in paths:
        try:
            out.append(_read_copy(path))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.warning("storage copy %s cannot be read: %s", path.name, exc)
    return sorted(out, key=lambda c: (c.made, c.id), reverse=True)


def _read_copy(path: Path) -> StorageCopy:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError(f"format {data.get('format')!r}")
    files = []
    for name, f in data["files"].items():
        if not _safe_name(name) or not _SHA.fullmatch(f["sha256"]):
            raise ValueError(f"bad file record {name!r}")
        files.append(StorageFile(name, int(f["size"]), f["sha256"], int(f["mtime_ns"])))
    made = datetime.strptime(data["made"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return StorageCopy(path.stem, made, str(data.get("label", "")), str(data.get("app", "")),
                       str(data.get("why", "")), tuple(sorted(files, key=lambda f: f.name)))


def _safe_name(name: str) -> bool:
    """A plain file name: never a path, never a temporary file."""
    return (bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name
            and ":" not in name and not name.startswith(".")
            and not name.lower().endswith(".part"))


# --- copies ---------------------------------------------------------------------------------------


def make_copy(vault_root: str | Path, *, label: str = "", why: str = "backup",
              timeout: float = LOCK_TIMEOUT) -> CopyResult:
    """A dated copy of the storage into the vault, unless it holds nothing and never did, or it
    did not change since the last copy (``skipped`` says which). Raises :class:`StorageBusy`
    or :class:`StorageError` (a file cannot be read or written)."""
    root = require_vault(vault_root)
    try:
        with lock(root, timeout=timeout):
            return _copy_locked(root, label=label, why=why)
    except OSError as exc:
        raise StorageError(f"The storage could not be copied ({exc.strerror or exc}).") from exc


def _copy_locked(root: Path, *, label: str, why: str) -> CopyResult:
    folder = root / STORAGE_DIR
    read: list[tuple[StorageFile, bytes]] = []
    for path in files_of(folder):
        data = path.read_bytes()
        st = path.stat()
        read.append((StorageFile(path.name, len(data), safety.sha256_bytes(data),
                                 st.st_mtime_ns), data))
    history = history_dir(root)
    latest = next(iter(copies(root)), None)
    if not read and latest is None:
        return CopyResult(None, SKIP_EMPTY)
    if latest is not None and _same(latest.files, [f for f, _d in read]):
        return CopyResult(None, SKIP_SAME)
    for f, data in read:
        _put_object(history, f.sha256, data)
    made = datetime.now(timezone.utc).replace(microsecond=0)
    copy_id = _new_id(history / COPIES, made)
    record = {"format": FORMAT, "made": made.strftime("%Y-%m-%dT%H:%M:%SZ"), "label": label,
              "app": appinfo.stamp(), "why": why,
              "files": {f.name: {"size": f.size, "sha256": f.sha256, "mtime_ns": f.mtime_ns}
                        for f, _d in read}}
    path = history / COPIES / f"{copy_id}.json"
    safety.atomic_write_bytes(path, json.dumps(record, indent=1).encode("utf-8"))
    return CopyResult(_read_copy(path))


def _same(a, b) -> bool:
    return {f.name: f.sha256 for f in a} == {f.name: f.sha256 for f in b}


def _new_id(folder: Path, made: datetime) -> str:
    base = made.strftime("%Y%m%d-%H%M%S")
    copy_id, n = base, 2
    while (folder / f"{copy_id}.json").exists():
        copy_id, n = f"{base}-{n}", n + 1
    return copy_id


def _object_path(history: Path, sha: str) -> Path:
    return history / OBJECTS / sha[:2] / sha


def _put_object(history: Path, sha: str, data: bytes) -> None:
    """Keep ``data`` once, under its sha256; a damaged stored copy is written again."""
    path = _object_path(history, sha)
    try:
        if safety.sha256_file(path) == sha:
            return
    except FileNotFoundError:
        pass
    safety.atomic_write_bytes(path, data)
    if safety.sha256_file(path) != sha:
        raise StorageError(f"A file of the storage did not read back whole from the vault "
                           f"({path.name[:12]}).")


def _get_object(history: Path, f: StorageFile) -> bytes:
    try:
        data = _object_path(history, f.sha256).read_bytes()
    except FileNotFoundError:
        data = None
    if data is None or safety.sha256_bytes(data) != f.sha256:
        raise StorageError(f"That copy is damaged ({f.name} is missing or changed in the "
                           f"vault). Nothing was changed.")
    return data


# --- restore --------------------------------------------------------------------------------------


def restore(vault_root: str | Path, copy_id: str, *,
            timeout: float = LOCK_TIMEOUT) -> StorageRestore:
    """Put the copy ``copy_id`` back: the storage then holds exactly its files. The storage as
    it is goes into a copy first (unless the last copy holds exactly that), so this restore can
    be undone by restoring that copy. Every file of ``copy_id`` is checked in the vault before
    anything changes. Raises :class:`StorageError`."""
    root = require_vault(vault_root)
    if not _COPY_ID.fullmatch(copy_id):
        raise StorageError(f"There is no storage copy named {copy_id!r}.")
    history = history_dir(root)
    try:
        with lock(root, timeout=timeout):
            path = history / COPIES / f"{copy_id}.json"
            try:
                chosen = _read_copy(path)
            except FileNotFoundError:
                raise StorageError(f"There is no storage copy named {copy_id!r}.") from None
            except (ValueError, KeyError, TypeError) as exc:
                raise StorageError(f"The storage copy {copy_id} cannot be read ({exc}). "
                                   "Nothing was changed.") from exc
            wanted = {f.name: (f, _get_object(history, f)) for f in chosen.files}
            before = _copy_locked(root, label=f"before restoring {copy_id}", why="restore")
            folder = root / STORAGE_DIR
            folder.mkdir(exist_ok=True)
            present = {p.name: p for p in files_of(folder)}
            written = removed = 0
            for name, (f, data) in wanted.items():
                target = folder / name
                if name in present and safety.sha256_file(target) == f.sha256:
                    continue
                safety.atomic_write_bytes(target, data)
                os.utime(target, ns=(f.mtime_ns, f.mtime_ns))
                written += 1
            for name, path in present.items():
                if name not in wanted:
                    path.unlink()
                    removed += 1
    except OSError as exc:
        raise StorageError(f"The storage could not be put back ({exc.strerror or exc}). "
                           "Restore the copy again to finish.") from exc
    return StorageRestore(copy_id, before.copy.id if before.copy else None, written, removed)


def read_items(vault_root: str | Path, *,
               timeout: float = LOCK_TIMEOUT) -> list[tuple[str, bytes, int]]:
    """Every file of the storage as (name, bytes, mtime_ns), read under the lock; none when
    there is no storage. For a zip of it."""
    root = require_vault(vault_root)
    folder = root / STORAGE_DIR
    if not folder.is_dir():
        return []
    with lock(root, timeout=timeout):
        return [(p.name, p.read_bytes(), p.stat().st_mtime_ns) for p in files_of(folder)]
