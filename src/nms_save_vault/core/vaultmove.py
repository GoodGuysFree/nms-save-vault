"""Moving a whole vault to another folder (GGF 2026-12-08: "If choosing an empty vault directory,
ask if they want to move the existing vault contents, or start a brand new one. Especially
important if there are items in storage!").

Everything in the vault goes: the version store, the organizer's records, the catalog, the
asset storage and its copies. Nothing in it names the vault's own folder (a store-mode vault,
checked on the owner's vault 2026-12-08), so the files go as they are.

How it never ends half done:

1. Under every lock of the vault (no live write, upgrade, thinning, backup, catalog change or
   storage change meanwhile), each file is copied into a staging folder beside the destination
   (``.<name>.moving-<random>``), written through to the disk, and read back against what was
   read; lock files are not copied (each app makes its own).
2. Only when every file is there and checked, the staging folder takes the destination's name.
   A move stopped before that leaves the vault as it was and at most a staging folder, which
   the next move into that place removes.
3. Then the settings that name the vault (NMS Save Vault's ``state.json`` and the pointer the
   other apps read) are made to name the new folder, when asked.
4. Last, the old folder's files are removed. A file that cannot be removed is left and said;
   the vault in the new folder is whole either way.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from . import catalog, discover, platform, safety, state, storage
from .organizer import store as orgstore
from .store.upgrade import upgrade_lock_path
from .store.versionstore import vault_lock, vault_mode

log = logging.getLogger(__name__)

STAGING = ".moving-"
#: The other apps sharing the vault, by their programs' names: a move waits until they close
#: (each keeps the vault open and would go on writing into the old folder).
OTHER_APPS = {"nms-save-vault": ("NMSSaveVault.exe", "nmsvault-cli.exe"),
              "nms-savecraft": ("NMSSavecraft.exe", "NMSSavecraft-console.exe")}
APP_NAMES = {"nms-save-vault": "NMS Save Vault", "nms-savecraft": "NMS Savecraft"}


class VaultMoveError(Exception):
    """The vault was not moved. ``refused``: it may not go there, or not now (nothing was
    written); else copying failed (the vault is as it was, nothing is left in the new place)."""

    def __init__(self, text: str, *, refused: bool) -> None:
        super().__init__(text)
        self.refused = refused


@dataclass(frozen=True)
class VaultMove:
    """What :func:`move_vault` did: the vault's new folder, how many files and bytes went,
    the settings files now naming it, and the old folder's files that could not be removed
    (relative names; empty when the old folder is gone)."""
    path: Path
    files: int
    bytes: int
    repointed: tuple[Path, ...]
    left_behind: tuple[str, ...]


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def running_apps(me: str, names_of: Callable[[], list[str]] | None = None) -> list[str]:
    """The other apps sharing the vault that run now (their names), besides ``me``."""
    try:
        names = {n.lower() for n in (names_of or safety._process_names)()}
    except OSError:
        return []
    return [APP_NAMES[app] for app, exes in OTHER_APPS.items()
            if app != me and any(e.lower() in names for e in exes)]


def check(src: Path, dest: Path, live_roots: Iterable[Path] = ()) -> None:
    """Refuse (:class:`VaultMoveError`, ``refused``) a move that may not be made: ``src`` not a
    vault in store mode, ``dest`` not an empty folder (or a new one in a folder that is there),
    one inside the other, ``dest`` inside a live save folder."""
    if not src.is_dir() or not catalog.looks_like_vault_dir(src):
        raise VaultMoveError("There is no vault to move in that folder.", refused=True)
    mode = vault_mode(src)
    if mode != "store":
        raise VaultMoveError(
            "This vault is being upgraded, or still has the old layout: finish the upgrade "
            "(Tools > Vault upgrade...) before moving it." if mode == "upgrading" else
            "This vault still has the old layout: upgrade it first (Tools > Vault upgrade...), "
            "then move it.", refused=True)
    if _inside(dest, src) or _inside(src, dest):
        raise VaultMoveError("The new folder is inside the vault, or holds it: choose a folder "
                             "apart from it.", refused=True)
    if (dest / catalog.PRE_UPGRADE_COPY).exists() or dest.is_file():
        raise VaultMoveError("Choose an empty folder for the vault.", refused=True)
    if dest.is_dir() and any(p for p in dest.iterdir()):
        raise VaultMoveError("That folder is not empty: choose an empty folder to move the "
                             "vault into.", refused=True)
    if not dest.parent.is_dir():
        raise VaultMoveError("The folder that should hold the vault cannot be found.",
                             refused=True)
    live = discover.live_folders([Path(r) for r in live_roots])
    if discover.is_inside(dest, live):
        raise VaultMoveError("That is inside a live save folder. A vault must be kept apart "
                             "from the saves it protects.", refused=True)


def _locked(src: Path, stack: ExitStack) -> None:
    """Every lock of the vault, all at once or none: live writes, upgrades and thinning, the
    store, the catalog, the storage."""
    locks = [(orgstore.liveop_lock_path(src), 0), (upgrade_lock_path(src), 0)]
    try:
        for path, timeout in locks:
            if path.parent.is_dir():
                stack.enter_context(safety.exclusive_lock(path, timeout=timeout))
        stack.enter_context(vault_lock(src)())
        stack.enter_context(safety.exclusive_lock(src / catalog.CATALOG_LOCK, timeout=5))
        if (src / storage.HISTORY_DIR).is_dir():
            stack.enter_context(storage.lock(src, timeout=5))
    except (safety.LockTimeout, RuntimeError, storage.StorageBusy) as exc:
        raise VaultMoveError("The vault is busy: an app is changing it now. Try again when it "
                             "is done.", refused=True) from exc


def _files(src: Path) -> list[Path]:
    """Every file of the vault but its lock files, by relative name."""
    out = []
    for dirpath, _dirs, names in os.walk(safety.long_path(src)):
        for name in names:
            if name.endswith(".lock"):
                continue
            out.append(Path(dirpath, name).relative_to(safety.long_path(src)))
    return sorted(out)


def _clear_staging(dest: Path) -> None:
    """A staging folder a stopped move into ``dest`` left behind."""
    for leftover in dest.parent.glob(f".{dest.name}{STAGING}*"):
        shutil.rmtree(safety.long_path(leftover), ignore_errors=True)


def move_vault(src: str | Path, dest: str | Path, *, live_roots: Iterable[Path] = (),
               progress: Callable[[int, int], None] | None = None, repoint: bool = True,
               me: str | None = None, host: platform.Host | None = None) -> VaultMove:
    """Move the vault at ``src`` into ``dest`` (an empty folder, or a new one); see the module.
    ``repoint``: the settings files that name ``src`` name ``dest`` afterwards. ``me``: the
    app asking (another app sharing the vault that runs refuses the move). Raises
    :class:`VaultMoveError`."""
    src, dest = Path(src), Path(dest)
    check(src, dest, live_roots)
    others = running_apps(me or "")
    if others:
        raise VaultMoveError(f"Close {' and '.join(others)} first: it has the vault open.",
                             refused=True)
    _clear_staging(dest)
    staging = dest.parent / f".{dest.name}{STAGING}{secrets.token_hex(4)}"
    with ExitStack() as stack:
        _locked(src, stack)
        files = _files(src)
        total, size = len(files), 0
        try:
            for n, rel in enumerate(files, 1):
                target = safety.long_path(staging / rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = safety.copy_and_hash(safety.long_path(src / rel), target)
                if safety.sha256_file(target) != digest:
                    raise VaultMoveError(f"{rel.as_posix()} did not read back whole in the new "
                                         "folder. The vault was not moved.", refused=False)
                size += target.stat().st_size
                if progress is not None:
                    progress(n, total)
            safety.fsync_tree(safety.long_path(staging))
            if dest.is_dir():
                dest.rmdir()                    # empty: checked above
            os.replace(safety.long_path(staging), safety.long_path(dest))
        except VaultMoveError:
            shutil.rmtree(safety.long_path(staging), ignore_errors=True)
            raise
        except OSError as exc:
            shutil.rmtree(safety.long_path(staging), ignore_errors=True)
            raise VaultMoveError(f"The vault could not be copied to the new folder "
                                 f"({exc.strerror or exc}). It was not moved.",
                                 refused=False) from exc
        except BaseException:
            shutil.rmtree(safety.long_path(staging), ignore_errors=True)
            raise
        repointed = tuple(repoint_settings(src, dest, host)) if repoint else ()
    left = _remove_old(src)
    return VaultMove(dest, total, size, repointed, tuple(left))


def repoint_settings(src: Path, dest: Path, host: platform.Host | None = None, *,
                     default: Path | None = None) -> list[Path]:
    """Make every settings file that names the vault ``src`` name ``dest``: NMS Save Vault's
    ``state.json`` files and the pointer other apps read (and the ``state.json`` it names).
    When ``src`` is the default vault folder (``default``, else
    :func:`locations.default_vault_dir`), NMS Save Vault's settings that name no vault use it
    (Savecraft 334: a default install's ``"vault": null``), so they name ``dest`` too. Only the
    ``vault`` field changes. Returns the files changed."""
    from . import locations

    candidates = list(state.state_candidates(host))
    paths = list(candidates)
    pointer = state.pointer_path(host)
    named = state._read_json(pointer).get("state")
    if isinstance(named, str) and named.strip():
        paths.append(Path(named))
    # NMS Save Vault's own settings: every state.json candidate (the installed app's, a run
    # from source's) and the one the pointer names, never the pointer itself; a file without
    # NMS Save Vault's "sources" is another app's (REVIEW_CORE CORE-03: the slice that left
    # out this process's own path also left out a source run's, the same file on Linux/macOS)
    vaults = [Path(named)] if isinstance(named, str) and named.strip() else []
    vaults += [p for p in candidates if not safety.same_path(p, pointer)]
    theirs = {os.path.normcase(os.path.abspath(p)) for p in vaults}
    try:
        at_default = safety.same_path(src, default or locations.default_vault_dir())
    except OSError:
        at_default = False
    done, seen = [], set()
    for path in paths:
        key = os.path.normcase(os.path.abspath(path))
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        try:
            raw = json.loads(path.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        vault = raw.get("vault")
        names_src = isinstance(vault, str) and vault.strip() and safety.same_path(vault, src)
        uses_default = (at_default and key in theirs and "sources" in raw
                        and (vault is None or (isinstance(vault, str) and not vault.strip())))
        if not (names_src or uses_default):
            continue
        raw["vault"] = str(dest)
        try:
            safety.atomic_write_bytes(path, json.dumps(raw, indent=2).encode("utf-8"),
                                      temp_prefix=path.name + ".tmp_")
        except OSError as exc:
            log.warning("%s was not changed to name the moved vault: %s", path.name, exc)
            continue
        done.append(path)
    # A pointer for the default vault names none ("vault" null): once the state.json it
    # names follows the move, it names the new folder too (REVIEW_CORE CORE-03).
    if (isinstance(named, str) and named.strip() and pointer.is_file()
            and any(safety.same_path(d, named) for d in done)
            and state._read_json(pointer).get("vault") is None):
        body = {"vault": str(dest), "state": named}
        try:
            safety.atomic_write_bytes(pointer, json.dumps(body).encode("utf-8"),
                                      temp_prefix=pointer.name + ".tmp_")
            done.append(pointer)
        except OSError as exc:
            log.warning("%s was not changed to name the moved vault: %s", pointer.name, exc)
    return done


def _remove_old(src: Path) -> list[str]:
    """Remove the old vault's files and folders, its lock files too; what cannot be removed is
    left and returned (relative names)."""
    left: list[str] = []
    root = safety.long_path(src)
    for dirpath, dirs, names in os.walk(root, topdown=False):
        for name in names:
            path = Path(dirpath, name)
            try:
                path.unlink()
            except OSError:
                left.append(path.relative_to(root).as_posix())
        for name in dirs:
            try:
                Path(dirpath, name).rmdir()
            except OSError:
                pass
    try:
        root.rmdir()
    except OSError:
        pass
    return left
